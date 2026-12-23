from django.urls import path

from wallet.views import (AccountCreateView, AtomicTransferView,
                          NaiveTransferView, ResetAccounts,
                          RowLockTransferView)

urlpatterns = [
    path("account/", AccountCreateView.as_view(), name="create-account"),
    path("reset/", ResetAccounts.as_view(), name="reset-accounts"),
    path("naive-transfer/", NaiveTransferView.as_view(), name="naive-transfer"),
    path("row-lock-transfer/", RowLockTransferView.as_view(), name="row-lock-transfer"),
    path("atomic-transfer/", AtomicTransferView.as_view(), name="atomic-transfer"),
]
