"""
Strategy 2: Row lock (pessimistic locking)

What it does:
    Opens a transaction and reads both accounts with select_for_update(), which
    locks those rows. Any other transfer that wants to lock them has to wait
    until this one commits, then it reads the updated balance.

    Example: Alice has $100 and two $80 transfers arrive together.
        1. Request A locks Alice's row and reads $100.
        2. Request B tries to lock the same row and waits.
        3. A saves $20 and commits, which releases the lock.
        4. B now reads $20 and is rejected.

Trade-offs:
    - It's correct, but transfers on the same account run one at a time, so a
      busy account becomes a bottleneck.
    - Waiting requests each hold a database connection.
    - It can deadlock: A -> B locks A then waits for B, while B -> A locks B then
      waits for A. Always locking rows in ID order prevents this.
    - It only protects against code that also locks or updates the row. A plain
      read elsewhere doesn't wait, so naive code can still overwrite the balance.

Why use it:
    It keeps the simple "read, check, save" flow and closes the gap. It's a good
    fit when the rules are too complex for a single UPDATE.
"""

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from wallet.models import Account
from wallet.serializers import TransferRequestSerializer


class RowLockTransferView(APIView):
    def post(self, request):
        serializer = TransferRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        with transaction.atomic():
            accounts = (
                Account.objects.select_for_update()
                .filter(first_name__in=[data["from_user"], data["to_user"]])
                .order_by("id")
            )

            for account in accounts:
                if account.first_name == data["from_user"]:
                    sender = account
                else:
                    receiver = account

            if sender.balance >= data["amount"]:
                sender.balance -= data["amount"]
                receiver.balance += data["amount"]
                sender.save()
                receiver.save()

                return Response(
                    {
                        "message": "Transfer successful",
                        "recipient": receiver.first_name,
                        "new_balance": receiver.balance,
                    },
                    status=status.HTTP_200_OK,
                )

            return Response(
                {
                    "message": "Transfer failed, sender balance too low",
                    "sender": sender.first_name,
                    "current_balance": sender.balance,
                    "amount_to_send": data["amount"],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
