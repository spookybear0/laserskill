from django.views import View
from django.shortcuts import render
from laserskill.models import Player, Game
from django.core.cache import cache

class IndexView(View):
    def get(self, request):
        """
        Handle GET requests for the index page.
        """

        predictive_accuracy = cache.get("predictive_accuracy", "N/A%")
        
        return render(request, "index.html", context={
            "total_players": Player.objects.count(),
            "total_ranked_games": Game.objects.filter(ranked=True).count(),
            "predictive_accuracy": predictive_accuracy,
        })