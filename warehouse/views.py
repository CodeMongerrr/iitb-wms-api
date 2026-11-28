from django.db.models import Count, Q, Sum
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from accounts.permissions import CanAudit, CanOperateStock

from .models import ALL_LOCATIONS, COLUMNS, ROWS, STORAGE_LOCATIONS, TRANSFER_POINT, Operation, Pallet, Shuttle
from .serializers import LoadSerializer, OperationSerializer, PalletSerializer, ShuttleSerializer
from .services import StockConflict, daily_occupancy, load_pallet, unload_location


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    return Response({"status": "ok"})


def stored_pallets():
    return Pallet.objects.filter(status=Pallet.Status.STORED).select_related("loaded_by")


def counts(occupied):
    return {"capacity": len(STORAGE_LOCATIONS), "occupied": occupied, "free": len(STORAGE_LOCATIONS) - occupied}


@api_view(["GET"])
def warehouse(request):
    """The whole floor in one response; the UI polls this."""
    by_location = {p.location: PalletSerializer(p).data for p in stored_pallets()}
    locations = [
        {
            "code": code,
            "kind": "transfer" if code == TRANSFER_POINT else "storage",
            "pallet": by_location.get(code),
        }
        for code in ALL_LOCATIONS
    ]
    return Response(
        {"columns": list(COLUMNS), "rows": list(ROWS), "locations": locations, "counts": counts(len(by_location))}
    )


@api_view(["POST"])
@permission_classes([CanOperateStock])
def load(request):
    serializer = LoadSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        pallet = load_pallet(request.user, serializer.validated_data)
    except StockConflict as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
    return Response(PalletSerializer(pallet).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([CanOperateStock])
def unload(request, code):
    code = code.upper()
    if code not in STORAGE_LOCATIONS:
        return Response({"detail": "Only storage locations A2 to E5 can be unloaded."}, status=status.HTTP_400_BAD_REQUEST)
    try:
        pallet = unload_location(request.user, code)
    except StockConflict as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
    return Response(PalletSerializer(pallet).data)


@api_view(["GET"])
def pallets(request):
    """Pallet records, newest first. ?status=stored|unloaded, ?q= matches number, barcode or product."""
    qs = Pallet.objects.select_related("loaded_by", "unloaded_by")
    if request.query_params.get("status") in Pallet.Status.values:
        qs = qs.filter(status=request.query_params["status"])
    q = request.query_params.get("q", "").strip()
    if q:
        qs = qs.filter(Q(pallet_number__icontains=q) | Q(barcode__icontains=q) | Q(product_name__icontains=q))
    return Response(PalletSerializer(qs[:200], many=True).data)


@api_view(["GET"])
@permission_classes([CanAudit])
def dashboard(request):
    stored = stored_pallets()
    by_product = (
        stored.values("product_name")
        .annotate(pallets=Count("id"), quantity=Sum("quantity"))
        .order_by("-pallets", "product_name")
    )
    recent = Operation.objects.select_related("user", "pallet")[:15]
    return Response(
        {
            "counts": counts(stored.count()),
            "history": daily_occupancy(),
            "by_product": list(by_product),
            "recent_operations": OperationSerializer(recent, many=True).data,
            "stored_pallets": PalletSerializer(stored.order_by("location"), many=True).data,
        }
    )


@api_view(["GET"])
def shuttle(request):
    obj = Shuttle.objects.order_by("id").first()
    if obj is None:
        return Response({"detail": "No shuttle configured. Run seed_demo."}, status=status.HTTP_404_NOT_FOUND)
    return Response(ShuttleSerializer(obj).data)
