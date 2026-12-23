from decimal import Decimal

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from wallet.models import Account
from wallet.serializers import AccountSerializer


class AccountCreateView(APIView):
    def post(self, request):
        serializer = AccountSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        account = serializer.save()

        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ResetAccounts(APIView):
    def post(self, request):
        Account.objects.update(balance=Decimal("100.00"))

        return Response({"message": "All accounts reset to 100.00"})
