"""
Strategy 1: Naive transfer (broken on purpose)

What it does:
    Reads both balances into Python, checks the sender has enough money,
    does the math in Python, then saves the new balances.

What's wrong with it:
    There is a gap between reading a balance and saving it. Another request can
    read the same balance during that gap, so both work from the same old number.

    Example: Alice has $100 and two $80 transfers arrive together.
        1. Request A reads $100.
        2. Request B reads $100 too, because A hasn't saved yet.
        3. A saves $20.
        4. B saves $20, overwriting A's result.
    She sent $160 but only had $100. This is called a "lost update".

    transaction.atomic() alone doesn't fix this. It makes the saves succeed or
    fail together, but it doesn't stop two requests reading the same old balance.

Why start here:
    It looks correct and passes when requests run one at a time. Seeing it break
    under load shows the problem the other strategies have to solve, and gives
    a baseline to compare them against.
"""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from wallet.models import Account
from wallet.serializers import TransferRequestSerializer


class NaiveTransferView(APIView):
    def post(self, request):
        serializer = TransferRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        sender = Account.objects.get(first_name=data["from_user"])
        receiver = Account.objects.get(first_name=data["to_user"])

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
