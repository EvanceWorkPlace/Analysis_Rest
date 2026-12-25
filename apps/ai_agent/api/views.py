from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.signals.models import Signal
from apps.trading.models import TradingProfile
from ..service import explain_signal

BANNER = ("Decision, entry, stop-loss and take-profit come from fixed rules. Any AI-written text only "
          "re-explains that evidence and cannot change it. Not financial advice.")


class LlmThrottle(UserRateThrottle):
    scope = "llm"


class Explanation(APIView):
    throttle_classes = [LlmThrottle]

    def get(self, request, pk):
        try:
            sig = Signal.objects.get(pk=pk)
        except Signal.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)
        profile = TradingProfile.objects.filter(user=request.user).first()
        out = explain_signal(sig, refresh=request.query_params.get("refresh") == "1",
                     llm_provider=profile.llm_provider if profile else None,
                     llm_model=profile.llm_model if profile else None)
        out.update(banner=BANNER, signal_id=sig.id)
        return Response(out)
