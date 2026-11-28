import re

from rest_framework import serializers

from .models import STORAGE_LOCATIONS, TRANSFER_POINT, Operation, Pallet, Shuttle

CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]*$")


class PalletSerializer(serializers.ModelSerializer):
    loaded_by = serializers.CharField(source="loaded_by.username", default=None, read_only=True)
    unloaded_by = serializers.CharField(source="unloaded_by.username", default=None, read_only=True)

    class Meta:
        model = Pallet
        fields = [
            "id", "pallet_number", "barcode", "product_name", "quantity", "location",
            "status", "loaded_at", "unloaded_at", "loaded_by", "unloaded_by",
        ]


class LoadSerializer(serializers.Serializer):
    """Input for the Load dialog. Codes are upper-cased so 'p-1' and 'P-1' are the same pallet."""

    pallet_number = serializers.CharField(max_length=40)
    barcode = serializers.CharField(min_length=4, max_length=64)
    product_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=100_000)
    location = serializers.CharField(max_length=2)

    def _code(self, value, label):
        # ASCII only, checked before upper-casing: "ß".upper() is "SS", which would change the code and its length.
        value = value.strip()
        if not value.isascii():
            raise serializers.ValidationError(f"{label} may contain only letters, digits and hyphens.")
        value = value.upper()
        if not CODE_RE.match(value):
            raise serializers.ValidationError(f"{label} may contain only letters, digits and hyphens.")
        return value

    def validate_pallet_number(self, value):
        value = self._code(value, "Pallet number")
        if Pallet.objects.filter(status=Pallet.Status.STORED, pallet_number=value).exists():
            raise serializers.ValidationError(f"Pallet {value} is already in the warehouse.")
        return value

    def validate_barcode(self, value):
        value = self._code(value, "Barcode")
        if Pallet.objects.filter(status=Pallet.Status.STORED, barcode=value).exists():
            raise serializers.ValidationError(f"Barcode {value} is already on a stored pallet.")
        return value

    def validate_product_name(self, value):
        return value.strip()  # CharField already rejects blank

    def validate_location(self, value):
        value = value.strip().upper()
        if value == TRANSFER_POINT:
            raise serializers.ValidationError("A1 is the transfer point, not a storage location.")
        if value not in STORAGE_LOCATIONS:
            raise serializers.ValidationError("Location must be a storage location from A2 to E5.")
        if Pallet.objects.filter(status=Pallet.Status.STORED, location=value).exists():
            raise serializers.ValidationError(f"{value} is already occupied.")
        return value


class OperationSerializer(serializers.ModelSerializer):
    user = serializers.CharField(source="user.username", default=None)
    pallet_number = serializers.CharField(source="pallet.pallet_number")
    product_name = serializers.CharField(source="pallet.product_name")

    class Meta:
        model = Operation
        fields = ["id", "kind", "location", "pallet_number", "product_name", "user", "created_at"]


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "battery_percent", "updated_at"]
