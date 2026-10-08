from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import ModelVersion


class ModelList(APIView):
    def get(self, request):
        rows = ModelVersion.objects.all()[:20]
        return Response({"models": [
            {"id": m.id, "name": m.name, "timeframe": m.timeframe, "pairs": m.pairs, "approved": m.approved,
             "active": m.active, "trained_at": m.trained_at.isoformat(), "threshold": m.threshold,
             "report": m.report} for m in rows]})
