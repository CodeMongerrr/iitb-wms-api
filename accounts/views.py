import os

from django.contrib.auth import authenticate
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from .models import User
from .permissions import IsAdmin
from .serializers import MeSerializer, SetPasswordSerializer, UserSerializer


class LoginThrottle(AnonRateThrottle):
    """Slows password guessing per client IP. The Playwright suite logs in often, so
    evaluation.json raises the limit; the hosted demo keeps the default."""

    rate = os.environ.get("LOGIN_THROTTLE_RATE", "30/min")


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def login(request):
    data = request.data if isinstance(request.data, dict) else {}  # a JSON list or string is just a bad login
    user = authenticate(
        username=str(data.get("username", "")).strip(),
        password=str(data.get("password", "")),
    )
    if user is None:  # wrong credentials and deactivated users look the same
        return Response({"detail": "Invalid username or password."}, status=status.HTTP_400_BAD_REQUEST)
    # One token per user, shared by that user's sessions.
    token, _ = Token.objects.get_or_create(user=user)
    return Response({"token": token.key, "user": MeSerializer(user).data})


@api_view(["POST"])
def logout(request):
    # shortcut: deletes the user's single token, so every session of that user logs out;
    # upgrade to per-session tokens (e.g. django-rest-knox) if that matters.
    Token.objects.filter(user=request.user).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
def me(request):
    return Response(MeSerializer(request.user).data)


def managed_user_or_404(pk):
    """Admin accounts are not editable through the API, which rules out lockout and escalation."""
    return get_object_or_404(User.objects.exclude(role=User.Role.ADMIN), pk=pk)


class UserList(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        users = User.objects.order_by("username")
        return Response([{**UserSerializer(u).data, "editable": u.role != User.Role.ADMIN} for u in users])

    def post(self, request):
        serializer = UserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class UserDetail(APIView):
    permission_classes = [IsAdmin]

    def patch(self, request, pk):
        user = managed_user_or_404(pk)
        serializer = UserSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if not user.is_active:
            Token.objects.filter(user=user).delete()
        return Response(serializer.data)

    def delete(self, request, pk):
        """Remove access: deactivate (keeps the audit trail) and end their sessions."""
        user = managed_user_or_404(pk)
        user.is_active = False
        user.save(update_fields=["is_active"])
        Token.objects.filter(user=user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@permission_classes([IsAdmin])
def set_password(request, pk):
    user = managed_user_or_404(pk)
    serializer = SetPasswordSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user.set_password(serializer.validated_data["password"])
    user.save(update_fields=["password"])
    Token.objects.filter(user=user).delete()  # old sessions end after a reset
    return Response(status=status.HTTP_204_NO_CONTENT)
