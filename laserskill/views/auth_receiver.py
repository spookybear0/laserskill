from django.views.decorators.csrf import csrf_exempt
from google.oauth2 import id_token
from google.auth.transport import requests
from django.http import HttpResponse
import os 
from laserskill.config import config
from laserskill.models import User

@csrf_exempt
def auth_receiver(request):
    """
    Google calls this URL after the user has signed in with their Google account.
    """
    token = request.POST["credential"]
 
    try:
        user_data = id_token.verify_oauth2_token(
            token, requests.Request(), config["oauth_client_id"]
        )
    except ValueError:
        return HttpResponse(status=403)
 
    # save their unique google id
    user, created = User.objects.get_or_create(google_id=user_data["sub"])

    # save the user data in the session

    request.session["user"] = {
        "id": user.id,
    }
 
    return HttpResponse(status=200)