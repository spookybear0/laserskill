from django.views import View
from django.views.generic.detail import DetailView
from django.shortcuts import render
from laserskill.models import Game, Player, SM5Game
from laserskill.matchmake import get_win_chance
from asgiref.sync import sync_to_async

class GameView(DetailView):
    model = Game
    template_name = "game.html"
    context_object_name = "game"
    http_method_names = ["get"]

    def get_object(self, queryset=None):
        """
        Override get_object to fetch the player based on the provided ID.
        """
        tdf_name = self.kwargs.get("tdf_name")
        return Game.objects.get(tdf_name=tdf_name)
    
    def sm5(self, game: SM5Game, context):
        context["rematchmake_obj"] = {}
        context["teams"] = game.get_teams()
        context["win_chances"] = game.get_win_chance_before_game(consider_site=False, consider_roles=False)

        # sort teams by score (including 10k bonus if applicable)
        context["teams"] = sorted(context["teams"], key=lambda team: team.score + game.get_team_score_adjustment(team), reverse=True)

        if game.ranked:
            # get entity end ratings ahead of time
            context["ratings"] = {}

            for team in context["teams"]:
                for entity in team.entity_starts.prefetch_related("entity_end").all():
                    context["ratings"][entity.entity_id] = {
                        "current": (
                            entity.entity_end.get_rating("current", use_site=False, consider_roles=False)
                        ).ordinal(),
                        "previous": (
                            entity.entity_end.get_rating("previous", use_site=False, consider_roles=False)
                        ).ordinal(),
                    }
                    

    def laserball(self, game, context):
        pass
    
    def get(self, request, *args, **kwargs):
        """
        Handle GET requests for the game detail page.
        """
        self.object = self.get_object()
        context = self.get_context_data(object=self.object)
        game = self.object

        if hasattr(game, "sm5game"):
            game = getattr(game, "sm5game")
            self.sm5(game, context)
        elif hasattr(game, "laserballgame"):
            game = getattr(game, "laserballgame")
            self.laserball(game, context)
            
        self.object = game
        context.update({
            "object": self.object,
            "game": self.object,
        })

        return self.render_to_response(context)