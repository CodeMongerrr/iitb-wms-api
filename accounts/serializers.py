from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import User

MANAGED_ROLES = [User.Role.AUDITOR, User.Role.TECHNICIAN]


class MeSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role"]


class UserSerializer(serializers.ModelSerializer):
    # Admins create and manage auditor/technician accounts only (see DESIGN.md).
    role = serializers.ChoiceField(choices=MANAGED_ROLES)
    password = serializers.CharField(write_only=True, required=False, max_length=128)

    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "password", "date_joined", "last_login"]
        read_only_fields = ["date_joined", "last_login"]

    def validate_username(self, value):
        # "Tech1" and "tech1" would look like the same person on every screen.
        if self.instance is None and User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return value

    def validate_password(self, value):
        validate_password(value)
        if any(ch.isspace() for ch in value):
            raise serializers.ValidationError("Password must not contain whitespace.")
        return value

    def validate(self, attrs):
        if self.instance is None and not attrs.get("password"):
            raise serializers.ValidationError({"password": "A password is required."})
        if self.instance is not None and "password" in attrs:
            raise serializers.ValidationError({"password": "Use the set-password endpoint."})
        if self.instance is not None and "username" in attrs and attrs["username"] != self.instance.username:
            raise serializers.ValidationError({"username": "Usernames cannot be changed."})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        validated_data.pop("is_active", None)  # new accounts start active (form posts send missing booleans as False)
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class SetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(max_length=128)

    validate_password = UserSerializer.validate_password
