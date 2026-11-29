import math
from typing import List, Union, Optional, TYPE_CHECKING
from copy import deepcopy
from .models.types import EntityType, IntRole
if TYPE_CHECKING:
    from .models import Game, Team
    from .models.sm5 import SM5Game

from openskill.models import BradleyTerryFull, BradleyTerryFullRating
from openskill.models.weng_lin.common import phi_major
import logging
from django.core.cache import cache
from django.tasks import task
from django_scheduled_tasks import periodic_task
from datetime import timedelta
import numpy as np

logger = logging.getLogger(__name__)

SM5_RANK_VERSION = 1
LASERBALL_RANK_VERSION = 1



# CONSTANTS
# optimized parameters using data on and before 11/23/2026

MU = 25
SIGMA = 25 / 3
BETA = 10.882139842299134 # default: 25/6 = 4.167
KAPPA = 0.0001
TAU = 0.01030296732485789 # default: 25/300

# margin is the minimum score difference that is considered an impressive win
# used after score is scaled so with margin = 0.6 and score scale 5000,
# an "impressive" win is a 3000 point difference
MARGIN = 0.5818137223301111 # default: 0.0
# normalize scores to a smaller scale, found from std deviation of score differences in ranked games
SCORE_SCALE = 5000 

FEED = 0.8 # has not been optimized yet
# How much of an average body's value is handed straight back to the enemy by
# being farmable. 0 = stock openskill behaviour (an extra body is worth its
# full rating just for existing); 1 = an average body is net-zero and a
# below-average one is a liability. Estimated from the two shared tdf logs by
# counting each score swing once at full value (zap 120, missile 600, friendly
# fire -120 against the shooter; base destroys and nukes have no victim):
# points fed / points contributed = 0.73 and 0.76, weakest players break even
# at 0.75-0.90, so the data brackets FEED at roughly 0.7-0.85. The estimation
# method recovers the true value on synthetic ground-truth ladders. When
# enough real uneven-roster games exist, re-fit by sweeping FEED in [0, 1]
# against actual outcomes and keep the best-predicting value.

# mu is for skill, sigma is for uncertainty/confidence
# the higher the mu, the better the player is expected to perform
# the higher the sigma, the less confident we are in the player's skill

# sm5

# TODO: possibly seperate damaged and downed events, but for now they are treated the same

# overall weight for an entire game (mu_weight, sigma_weight) = (1, 1) ( rate([team1, team2]) )
# this is for the overall game outcome (win/loss) which rates all players at once
# the multipliers for mu and sigma are both 1


SM5_HIT_WEIGHT_MU = 0.09818703492481182 # skill weight for hits in sm5
SM5_HIT_WEIGHT_SIGMA = SM5_HIT_WEIGHT_MU * 0.5498229978868315 # uncertainty weight for hits in sm5

SM5_HIT_MEDIC_WEIGHT_MU = SM5_HIT_WEIGHT_MU * 0.5123975639617562  # skill weight for medic hits in sm5
SM5_HIT_MEDIC_WEIGHT_SIGMA = SM5_HIT_WEIGHT_SIGMA * 1.8348784618977663  # uncertainty weight for medic hits in sm5


SM5_MISSILE_WEIGHT_MU = SM5_HIT_WEIGHT_MU * 2.6319980238728635  # skill weight for missile hits in sm5
SM5_MISSILE_WEIGHT_SIGMA = SM5_HIT_WEIGHT_SIGMA * 0.6130815677830519  # uncertainty weight for missile hits in sm5

SM5_MISSILE_MEDIC_WEIGHT_MU = SM5_HIT_WEIGHT_MU * 2.6319980238728635 * 0.5123975639617562  # skill weight for medic missiles in sm5
SM5_MISSILE_MEDIC_WEIGHT_SIGMA = SM5_HIT_WEIGHT_SIGMA * 0.6130815677830519 * 1.8348784618977663  # uncertainty weight for medic missiles in sm5

# sm5 role specific multipliers (multiply the above weights by these for role specific ratings)


SM5_ROLE_WEIGHT_MULTIPLIERS = {
    IntRole.COMMANDER: (1, 1),
    IntRole.HEAVY: (1, 1),
    IntRole.SCOUT: (1, 1),
    # give more uncertainty weight to ammo/medic players since their role is less combat focused
    IntRole.AMMO: (1, 1.1),
    IntRole.MEDIC: (1, 1.25),
}

# laserball

# TODO: check if weight_sigma should be the same for all events like in sm5
# TODO: possibily only use overall game ratings for laserball to make ratings
# fully depend on the game outcome, not individual events

LB_STEAL_WEIGHT_MU = 0.2  # skill weight for steals in laserball
LB_STEAL_WEIGHT_SIGMA = 0.2  # uncertainty weight for steals in laserball

LB_GOAL_WEIGHT_MU = 0.75  # skill weight for goals in laserball
LB_GOAL_WEIGHT_SIGMA = 0.75  # uncertainty weight for goals in laserball

LB_ASSIST_WEIGHT_MU = 0.2  # skill weight for assists in laserball
LB_ASSIST_WEIGHT_SIGMA = 0.2  # uncertainty weight for assists in laserball

def predict_win(self, teams: List[List[BradleyTerryFullRating]]) -> List[Union[int, float]]:
    # Check Arguments
    self._check_teams(teams)

    n = len(teams)

    # uneven team adjustment is only implemented for 2 teams

    # 2 Player Case
    if n == 2:
        teams_ratings = self._calculate_team_ratings(teams)
        a = teams_ratings[0]
        b = teams_ratings[1]

        # CUSTOM ADDITION: per-body feed cost.
        # In SM5 a player both scores points and concedes ("feeds") them,
        # so a body's worth is measured against an ABSENT player, not a
        # zero-skill floor. Subtracting zeta per body cancels exactly when
        # team sizes are equal (even matchups are unchanged) and removes
        # the +mu "existence bonus" an extra body otherwise gets.
        # Unlike the previous mu-inflation approach this does NOT mutate
        # the rating objects passed in.
        zeta = FEED * self.mu
        mu_a = a.mu - len(teams[0]) * zeta
        mu_b = b.mu - len(teams[1]) * zeta

        total_player_count = len(teams[0]) + len(teams[1])

        result = phi_major(
            (mu_a - mu_b)
            / math.sqrt(
                total_player_count * self.beta ** 2
                + a.sigma_squared
                + b.sigma_squared
            )
        )

        return [result, 1 - result]

    # TODO: Implement uneven team adjustment for 3 and 4 teams
    return BradleyTerryFull.predict_win(self, teams)

BradleyTerryFull.predict_win = predict_win

# use margin for overall matches (score diff has an effect)
model = BradleyTerryFull(MU, SIGMA, BETA, KAPPA, tau=TAU, limit_sigma=True, margin=MARGIN)
# encounter uses tau=0 to avoid sigma inflation
encounter_model = BradleyTerryFull(MU, SIGMA, BETA, KAPPA, tau=0, limit_sigma=True)
Rating = BradleyTerryFullRating

def introle_to_name(role: int):
    from .models.types import IntRole
    return IntRole(role).to_role().value

BLANK_RATING_PER_SITE = {
    "sm5": {
        "mu": MU,
        "sigma": SIGMA
    },
    "commander": {
        "mu": MU,
        "sigma": SIGMA
    },
    "heavy": {
        "mu": MU,
        "sigma": SIGMA
    },
    "scout": {
        "mu": MU,
        "sigma": SIGMA
    },
    "ammo": {
        "mu": MU,
        "sigma": SIGMA
    },
    "medic": {
        "mu": MU,
        "sigma": SIGMA
    },
    "laserball": {
        "mu": MU,
        "sigma": SIGMA
    }
}

BLANK_ENTITY_RATING = {
    "previous": {
        "global": {
            "mu": MU,
            "sigma": SIGMA
        },
        "global_role": {
            "mu": MU,
            "sigma": SIGMA
        },
        "site": {
            "mu": MU,
            "sigma": SIGMA
        },
        "site_role": {
            "mu": MU,
            "sigma": SIGMA
        }
    },
    "current": {
        "global": {
            "mu": MU,
            "sigma": SIGMA
        },
        "global_role": {
            "mu": MU,
            "sigma": SIGMA
        },
        "site": {
            "mu": MU,
            "sigma": SIGMA
        },
        "site_role": {
            "mu": MU,
            "sigma": SIGMA
        }
    }
}

# Player object that we use when a player isn't logged in.
# we just assume the default rating for that player, and we don't save the rating back to the database
# (the rating has high uncertainty)
# TODO: possibly allow this rating to change throughout the game to improve the accuracy as the game goes on
class FakeDefaultPlayer:
    def __init__(self, site_id: int):
        self.ratings = {"global": deepcopy(BLANK_RATING_PER_SITE), site_id: deepcopy(BLANK_RATING_PER_SITE)}
        self.entity_id = None

    def save(self):
        pass

    async def asave(self):
        pass

def get_normalized_scores(teams: List["Team"], winner: "Team") -> list[float]:
    raw1 = float(teams[0].score or 0)
    raw2 = float(teams[1].score or 0)
    norm_diff = (raw1 - raw2) / SCORE_SCALE

    if winner == teams[0]:
        norm_diff = max(norm_diff, 0.25)
    elif winner == teams[1]:
        norm_diff = min(norm_diff, -0.25)
    else:
        return [0.0, 0.0]

    norm_diff = float(np.clip(norm_diff, -3.0, 3.0))
    return [norm_diff, 0.0] if norm_diff > 0 else [0.0, -norm_diff]

def update_sm5_rankings(game: "SM5Game") -> bool:
    """
    Updates the sm5 ratings for a game
    it first calculates the individual player ratings
    then it calculates the team ratings
    then it updates the player ratings through openskill

    returns: True if successful, False if not
    it could return False if the game is not ranked
    """
    if not game.ranked:
        return False
    
    from .models import Player
    
    # pre load data

    entity_starts = list(
        game.entity_starts.filter(type=EntityType.PLAYER).select_related("team")
    )
    starts_by_id = {es.entity_id: es for es in entity_starts}

    entity_ends = list(
        game.entity_ends.filter(entity__type=EntityType.PLAYER).select_related("entity")
    )

    all_entity_ids = {es.entity_id for es in entity_starts} | {
        ee.entity.entity_id for ee in entity_ends
    }
    players_by_id = {
        p.entity_id: p for p in Player.objects.filter(entity_id__in=all_entity_ids)
    }

    def get_tracks(ratings_dict: dict, role_name: str) -> dict:
        return {
            "global": ratings_dict["global"]["sm5"],
            "global_role": ratings_dict["global"][role_name],
            "site": ratings_dict[game.site_id]["sm5"],
            "site_role": ratings_dict[game.site_id][role_name],
        }
    
    logger.info(f"Updating SM5 rankings for game {game.tdf_name} (ID: {game.id})")
    
    from .models import Event, Player, EventType, IntRole, EntityStart, EntityEnd

    

    # give every logged in player a rating for this site if they don't have one yet
    for player in players_by_id.values():
        if not player.ratings:
            player.ratings = {
                "global": deepcopy(BLANK_RATING_PER_SITE),
                game.site_id: deepcopy(BLANK_RATING_PER_SITE),
            }
        elif game.site_id not in player.ratings:
            player.ratings[game.site_id] = deepcopy(BLANK_RATING_PER_SITE)

    # record previous rating and for each entity end object
    for entity_end in entity_ends:
        player = players_by_id.get(entity_end.entity.entity_id)
        ratings = (
            player.ratings
            if player
            else {
                "global": deepcopy(BLANK_RATING_PER_SITE),
                game.site_id: deepcopy(BLANK_RATING_PER_SITE),
            }
        )
        tracks = get_tracks(ratings, introle_to_name(entity_end.entity.role))
        entity_end.ratings = {
            "previous": {
                k: {"mu": v["mu"], "sigma": v["sigma"]} for k, v in tracks.items()
            }
        }

    teams = game.get_teams()
    team1, team2 = [], []
    for es in entity_starts:
        player = players_by_id.get(es.entity_id) or FakeDefaultPlayer(game.site_id)
        if es.team.color_name == teams[0].color_name:
            team1.append((player, es))
        else:
            team2.append((player, es))

    team1_ids = {es.entity_id for _, es in team1}
    medic_debt = {
        "team1": {"global": 0.0, "global_role": 0.0, "site": 0.0, "site_role": 0.0},
        "team2": {"global": 0.0, "global_role": 0.0, "site": 0.0, "site_role": 0.0},
    }

    STANDARD_EVENTS = {EventType.DAMAGED_OPPONENT, EventType.DOWNED_OPPONENT}
    MISSILE_EVENTS = {EventType.MISSILE_DAMAGE_OPPONENT, EventType.MISSILE_DOWN_OPPONENT}

    # go through all events for each game
    
    def process_event(event: Event):
        if event.type in STANDARD_EVENTS:
            hit_mu, hit_sigma = SM5_HIT_WEIGHT_MU, SM5_HIT_WEIGHT_SIGMA
            medic_mu, medic_sigma = SM5_HIT_MEDIC_WEIGHT_MU, SM5_HIT_MEDIC_WEIGHT_SIGMA
        elif event.type in MISSILE_EVENTS:
            hit_mu, hit_sigma = SM5_MISSILE_WEIGHT_MU, SM5_MISSILE_WEIGHT_SIGMA
            medic_mu, medic_sigma = SM5_MISSILE_MEDIC_WEIGHT_MU, SM5_MISSILE_MEDIC_WEIGHT_SIGMA
        else:
            return

        shooter_es = starts_by_id.get(event.entity1)
        target_es = starts_by_id.get(event.entity2)
        if not shooter_es or not target_es:
            return

        shooter_player = players_by_id.get(shooter_es.entity_id)
        target_player = players_by_id.get(target_es.entity_id)
        if not shooter_player or not target_player:
            return

        s_tracks = get_tracks(shooter_player.ratings, introle_to_name(shooter_es.role))
        t_tracks = get_tracks(target_player.ratings, introle_to_name(target_es.role))

        is_target_medic = IntRole(target_es.role) == IntRole.MEDIC
        s_base_mu = medic_mu if is_target_medic else hit_mu
        s_base_sigma = medic_sigma if is_target_medic else hit_sigma

        s_role_mu, s_role_sigma = SM5_ROLE_WEIGHT_MULTIPLIERS.get(shooter_es.role, (1, 1))
        t_role_mu, t_role_sigma = SM5_ROLE_WEIGHT_MULTIPLIERS.get(target_es.role, (1, 1))

        team_key = "team1" if target_es.entity_id in team1_ids else "team2"

        for track_name in ("global", "global_role", "site", "site_role"):
            s_dict = s_tracks[track_name]
            t_dict = t_tracks[track_name]

            out = encounter_model.rate(
                [
                    [Rating(s_dict["mu"], s_dict["sigma"])],
                    [Rating(t_dict["mu"], t_dict["sigma"])],
                ],
                ranks=[0, 1]
            )

            is_role_track = track_name.endswith("_role")
            s_w_mu = s_base_mu * (s_role_mu if is_role_track else 1.0)
            s_w_sigma = s_base_sigma * (s_role_sigma if is_role_track else 1.0)
            t_w_mu = hit_mu * (t_role_mu if is_role_track else 1.0)
            t_w_sigma = hit_sigma * (t_role_sigma if is_role_track else 1.0)

            s_delta_mu = (out[0][0].mu - s_dict["mu"]) * s_w_mu
            t_delta_mu = (out[1][0].mu - t_dict["mu"]) * t_w_mu

            s_dict["mu"] += s_delta_mu
            s_dict["sigma"] += (out[0][0].sigma - s_dict["sigma"]) * s_w_sigma

            t_dict["mu"] += t_delta_mu
            t_dict["sigma"] += (out[1][0].sigma - t_dict["sigma"]) * t_w_sigma

            if is_target_medic:
                medic_debt[team_key][track_name] += s_delta_mu + t_delta_mu
    
    for event in game.events.filter(
        type__in=[EventType.DAMAGED_OPPONENT, EventType.DOWNED_OPPONENT,
            EventType.MISSILE_DAMAGE_OPPONENT,
            EventType.MISSILE_DOWN_OPPONENT]
    ).order_by("time").all():  # only get the events that we need
        process_event(event)

    # distribute "medic debt" to only logged in players to prevent rating inflation
    for team_key, roster in (("team1", team1), ("team2", team2)):
        logged_in = [(p, es) for p, es in roster if p.entity_id in players_by_id]
        if not logged_in:
            continue
        for track_name, debt in medic_debt[team_key].items():
            if debt != 0.0:
                share = debt / len(logged_in)
                for player, es in logged_in:
                    get_tracks(player.ratings, introle_to_name(es.role))[track_name]["mu"] -= share

    # rate game

    # get teams from cache

    scores = get_normalized_scores(teams, game.winner)

    for track_name in ("global", "global_role", "site", "site_role"):
        t1_dicts = [get_tracks(p.ratings, introle_to_name(es.role))[track_name] for p, es in team1]
        t2_dicts = [get_tracks(p.ratings, introle_to_name(es.role))[track_name] for p, es in team2]

        t1_new, t2_new = model.rate(
            [
                [Rating(d["mu"], d["sigma"]) for d in t1_dicts],
                [Rating(d["mu"], d["sigma"]) for d in t2_dicts],
            ],
            scores=scores
        )

        for d, r in zip(t1_dicts + t2_dicts, t1_new + t2_new):
            d["mu"], d["sigma"] = r.mu, r.sigma

    # record current ratings (after game) for each entity end
    for entity_end in entity_ends:
        player = players_by_id.get(entity_end.entity.entity_id)
        ratings = (
            player.ratings
            if player
            else {
                "global": deepcopy(BLANK_RATING_PER_SITE),
                game.site_id: deepcopy(BLANK_RATING_PER_SITE),
            }
        )
        tracks = get_tracks(ratings, introle_to_name(entity_end.entity.role))
        entity_end.ratings["current"] = {
            k: {"mu": v["mu"], "sigma": v["sigma"]} for k, v in tracks.items()
        }

    # update database from the in memory ratings (all at once!)
    if players_by_id:
        Player.objects.bulk_update(players_by_id.values(), ["ratings"])
    if entity_ends:
        EntityEnd.objects.bulk_update(entity_ends, ["ratings"])

    return True


def update_laserball_rankings(game: "Game"):
    pass # TODO: rankings for laserball games

def reset_rankings():
    """
    Reset all player rankings to default values
    """
    from .models import Player

    logger.info("Resetting all player rankings to default values")

    for player in Player.objects.all():
        player.ratings = {"global": deepcopy(BLANK_RATING_PER_SITE)}
        player.save()

def recalculate_rankings(start_game_id: Optional[int] = None):
    """
    Recalculate all player rankings from scratch
    """
    from .models import SM5Game, Game



    logger.info("Recalculating all player rankings from scratch")

    

    query = SM5Game.objects.filter(ranked=True).order_by("start_time")

    if start_game_id is not None:
        game = SM5Game.objects.filter(id=start_game_id).first()
        query = query.filter(start_time__gt=game.start_time)
    else:
        reset_rankings()
    
    length = query.count()

    i = 0
    for game in query.all():
        logger.info(f"Processing game {i + 1}/{length}: {game.tdf_name} (ID: {game.id})")
        update_sm5_rankings(game)
        i += 1

    #for game in LaserballGame.objects.filter(ranked=True).order_by("start_time").all():
    #    update_laserball_rankings(game)

@periodic_task(interval=timedelta(hours=24))
@task
def calculate_predictive_accuracy() -> float:
    """
    Get the predictive accuracy of the current ratings
    """

    from .models import SM5Game, Game, Player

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