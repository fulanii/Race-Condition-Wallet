"""
Strategy 3: Atomic update (conditional UPDATE)

What it does:
    Doesn't read the balance into Python at all. It tells Postgres "subtract 80,
    but only if the balance is at least 80", so the check and the change happen
    in one UPDATE, using filter(balance__gte=...) and F("balance").

    The UPDATE returns how many rows changed: 1 means the debit worked, 0 means
    there wasn't enough money (or the account doesn't exist).

    Example: Alice has $100 and two $80 transfers arrive together.
        1. Request A's UPDATE changes her balance to $20.
        2. Request B's UPDATE waits for A to commit, then rechecks the condition.
        3. $20 is less than $80, so B changes 0 rows and is rejected.

Trade-offs:
    - It's correct, but only if the balance check is inside the UPDATE. Checking
      in Python first and then using F() brings the race back, and balances can
      go negative.
    - The debit and credit are two UPDATEs, so they still need
      transaction.atomic(), or a crash between them loses money.
    - It can still deadlock if the rows aren't updated in a consistent order.
    - 0 rows changed doesn't say why it failed.
    - update() skips save(), signals, and auto_now, so updated_at won't change
      unless it's set explicitly.

Why use it:
    Rows are locked for less time and there are fewer queries, so it's usually
    the fastest option when the rule fits in one statement.
"""

from django.db import transaction
from django.db.models import F
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from wallet.models import Account
from wallet.serializers import TransferRequestSerializer


class AtomicTransferView(APIView):
    def post(self, request):
        serializer = TransferRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        with transaction.atomic():

            # Take the money from the sender, only if they have enough.
            # The check (balance__gte) and the subtraction (F) are one query.
            # updated = how many rows changed: 1 = it worked, 0 = balance too low
            updated = Account.objects.filter(
                first_name=data["from_user"], balance__gte=data["amount"]
            ).update(balance=F("balance") - data["amount"])

            if updated == 0:
                return Response(
                    {
                        "message": "Transfer failed, sender balance too low",
                        "sender": data["from_user"],
                        "amount_to_send": data["amount"],
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Give the money to the receiver. No check needed when adding.
            Account.objects.filter(first_name=data["to_user"]).update(
                balance=F("balance") + data["amount"]
            )

            # We never read a balance, so fetch it now just for the response
            receiver = Account.objects.get(first_name=data["to_user"])

            return Response(
                {
                    "message": "Transfer successful",
                    "recipient": receiver.first_name,
                    "new_balance": receiver.balance,
                },
                status=status.HTTP_200_OK,
            )
