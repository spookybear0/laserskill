from django_scheduled_tasks import periodic_task
from django.tasks import task
from django.core.cache import cache
from datetime import timedelta, datetime
from asgiref.sync import async_to_sync
import logging

logger = logging.getLogger(__name__)

@periodic_task(interval=timedelta(hours=24))
@task
def calculate_predictive_accuracy() -> float:
    """
    Get the predictive accuracy of the current ratings
    """

    from .models import SM5Game, EntityType
    from .rating import model

    logger.info("Calculating predictive accuracy of current ratings")

    total_games = 0
    correct_predictions = 0

    games = SM5Game.objects.filter(ranked=True).order_by("start_time").all()

    for i, game in enumerate(games):
        teams = game.get_teams()
        
        if len(teams) != 2:
            continue

        team1 = []
        team2 = []

        for entity_end in game.entity_ends.filter(entity__type=EntityType.PLAYER).select_related("entity").all():
            team_color = entity_end.entity.team.color_name
            rating = entity_end.get_rating("previous", False, False)

            if team_color == (teams[0].color_name):
                team1.append(rating)
            else:
                team2.append(rating)

        prediction = model.predict_win([team1, team2])

        game_winner = game.winner
        winner_enum = game_winner.enum if game_winner else None
        if winner_enum == teams[0].enum:
            actual_result = [1, 0] # team 1 won, team 2 lost
        elif winner_enum == teams[1].enum:
            actual_result = [0, 1] # team 2 won, team 1 lost
        else:
            actual_result = [0.5, 0.5] # tie

        total_games += 1
        
        if (prediction[0] > prediction[1] and actual_result[0] > actual_result[1]) or \
           (prediction[0] < prediction[1] and actual_result[0] < actual_result[1]) or \
           (prediction[0] == prediction[1] and actual_result[0] == actual_result[1]):
            correct_predictions += 1

        logger.debug(f"Game {i + 1}/{len(games)}: {game.tdf_name} (ID: {game.id}) {correct_predictions}/{total_games} ({correct_predictions/total_games:.2%})")

    accuracy = correct_predictions / total_games if total_games > 0 else 0

    logger.info(f"Predictive accuracy: {accuracy:.2%} ({correct_predictions}/{total_games})")

    cache.set("predictive_accuracy", accuracy, timeout=60*60*25) # cache for 25 hours

    return accuracy

@periodic_task(interval=timedelta(hours=2))
@task
def import_tdfs_task() -> None:
    from .tdf import download_tdfs, mass_parse_tdfs
    from .models import Game
    # download tdfs from lfstats and laserforce_ranking
    # TODO: switch auto upload to laserskill.net

    # get games a month old or newer than our most recent game in the database, whichever is newer

    recent_game = Game.objects.order_by("-start_time").first()

    if recent_game:
        start_date = (recent_game.start_time - timedelta(days=30)).strftime("%Y-%m-%d")
    else:
        start_date = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")

    # download tdfs from lfstats.com

    # TODO: laserball
    download_tdfs(start_date, "sm5")

    # download tdfs from laserforce_ranking

    #async_to_sync(download_legacy_tdf)()

    # parse tdfs / update ratings

    async_to_sync(mass_parse_tdfs)()