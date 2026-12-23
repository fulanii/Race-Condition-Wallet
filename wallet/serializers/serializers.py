from decimal import Decimal

from rest_framework import serializers

from wallet.models import Account


# Account
class AccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ["id", "first_name", "balance"]

    def validate_first_name(self, value: str | None) -> str | None:
        formated_name = value.strip().title()
        check = Account.objects.filter(first_name__iexact=formated_name).exists()

        if check:
            raise serializers.ValidationError("A user with this name already exists.")

        return formated_name


# Transfer
class TransferRequestSerializer(serializers.Serializer):
    from_user = serializers.CharField()
    to_user = serializers.CharField()
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01")
    )

    def validate_from_user(self, value: str | None) -> str | None:
        formated_name = value.strip().title()
        check = Account.objects.filter(first_name__iexact=formated_name).exists()

        if not check:
            raise serializers.ValidationError("This user doesn't exists.")

        return formated_name

    def validate_to_user(self, value: str | None) -> str | None:
        formated_name = value.strip().title()
        check = Account.objects.filter(first_name__iexact=formated_name).exists()

        if not check:
            raise serializers.ValidationError("This user doesn't exists.")

        return formated_name

    def validate(self, data: dict) -> dict:
        check = data["from_user"] == data["to_user"]

        if check:
            raise serializers.ValidationError("You can't transfer money to yourself.")

        return data
