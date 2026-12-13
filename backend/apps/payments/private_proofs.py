"""Staff-only, non-cacheable payment proof delivery."""
import mimetypes
from pathlib import Path

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from apps.authentication.permissions import IsAdminRole
from apps.payments.models import Payment, PaymentVerification


class PrivatePaymentProofView(APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]

    def get(self, request, kind, pk):
        if kind == "payment":
            item = get_object_or_404(Payment, pk=pk)
            proof = item.payment_proof
        elif kind == "verification":
            item = get_object_or_404(PaymentVerification, pk=pk)
            proof = item.proof_file
        else:
            raise Http404
        if not proof:
            raise Http404
        try:
            file_handle = proof.open("rb")
        except (FileNotFoundError, OSError, ValueError):
            raise Http404
        # Only ordinary image types may display inline. Everything else is a
        # download; never render untrusted HTML or SVG in the application's origin.
        content_type, _ = mimetypes.guess_type(proof.name)
        inline = content_type in {"image/png", "image/jpeg", "image/gif", "image/webp"}
        response = FileResponse(file_handle, content_type=content_type if inline else "application/octet-stream", as_attachment=not inline, filename=Path(proof.name).name)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response
