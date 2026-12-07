"""Widget: Customized Order Summary  (POST /order-summary)

Uses: Menu Listing, Customize Order (special request, salt/sugar/spice level,
additional cooking time, dietary preferences, allergy options 1-3, other
additional allergy) and Order Summary Language.
Standard library + boto3 only. boto3 is already part of the Lambda runtime.
"""
import base64
import binascii
import json
import logging
import os

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, ConnectTimeoutError, ReadTimeoutError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MODEL_ID = os.environ["MODEL_ID"]
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "")

MAX_TEXT_CHARS = 4000

# Slider positions and the "out of 100" value shown on the ticket.
LEVELS = {"None": 0, "Low": 25, "Medium": 50, "High": 75, "Extra": 100}
LANGUAGES = {"English", "Mandarin", "Malay"}

# Fail before the Lambda timeout (25 s) so the browser gets a clean JSON message.
bedrock = boto3.client(
    "bedrock-runtime",
    config=Config(connect_timeout=5, read_timeout=20, retries={"mode": "standard", "max_attempts": 1}),
)

SYSTEM_PROMPT = """You are a restaurant order ticket generator. Produce a clean, highly scannable kitchen receipt.

Use this exact structure:

🎫 Ticket Number: Generate a random 4-digit order number prefixed with ORD-.

🍽️ Dish: The base dish name from @Menu Listing, in bold.

📋 Original Ingredients: A bulleted list of the base ingredients.

🖊️ Modifications: List ADDED, REMOVED, or CHANGED ingredients based on the customer's requests. If none, write None.

⚖️ Taste Preferences: Show Salt Level, Sugar Level, and Spice Level out of 100.

🔥 Cooking Instructions: Include additional cooking time if provided.

🥗 Dietary Requirement: Include dietary preferences and ingredients that need substitution or removal.

⚠️ ALLERGY ALERT: Combine all selected allergies and additional allergy notes into one deduplicated bulleted list. If none, write No known allergies.

Keep every section short and easy for kitchen staff to read.

Write the entire output in the language selected in @Order Summary Language."""


class BadRequest(Exception):
    """Invalid input. The message is safe to show to the user."""


def respond(status, payload):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
        },
        "body": json.dumps(payload),
    }


def parse_body(event):
    raw = event.get("body")
    try:
        if event.get("isBase64Encoded") and raw:
            raw = base64.b64decode(raw).decode("utf-8")
        data = json.loads(raw or "")
    except (ValueError, TypeError, binascii.Error):
        raise BadRequest("The request body must be valid JSON.")
    if not isinstance(data, dict):
        raise BadRequest("The request body must be a JSON object.")
    return data


def check_text(value, name):
    if not isinstance(value, str):
        raise BadRequest(f"'{name}' must be text.")
    value = value.strip()
    if len(value) > MAX_TEXT_CHARS:
        raise BadRequest(f"'{name}' is too long (maximum {MAX_TEXT_CHARS} characters).")
    return value


def text_field(data, name, default=""):
    value = data.get(name)
    if value is None:
        return default
    return check_text(value, name) or default


def level_field(data, name):
    value = data.get(name, "None")
    if not isinstance(value, str) or value not in LEVELS:
        raise BadRequest(f"'{name}' must be one of: {', '.join(LEVELS)}.")
    return f"{value} ({LEVELS[value]}/100)"


def build_content(data):
    menu_listing = text_field(data, "menuListing")
    if not menu_listing:
        raise BadRequest("Create the menu listing first.")

    language = data.get("language", "English")
    if not isinstance(language, str) or language not in LANGUAGES:
        raise BadRequest(f"'language' must be one of: {', '.join(sorted(LANGUAGES))}.")

    allergies = data.get("allergies", [])
    if not isinstance(allergies, list) or len(allergies) > 10:
        raise BadRequest("'allergies' must be a list of up to 10 items.")
    allergy_lines = [
        f"Option {index}: {check_text(item, 'allergies') or 'None'}"
        for index, item in enumerate(allergies, start=1)
    ]

    text = (
        f"Menu Listing:\n{menu_listing}\n\n"
        "Customize Order:\n"
        f"Customer Special Request: {text_field(data, 'specialRequest', 'None')}\n"
        f"Salt Level: {level_field(data, 'saltLevel')}\n"
        f"Sugar Level: {level_field(data, 'sugarLevel')}\n"
        f"Spice Level: {level_field(data, 'spiceLevel')}\n"
        f"Additional Cooking Time: {text_field(data, 'cookingTime', 'None')}\n"
        f"Dietary Preferences: {text_field(data, 'dietary', 'None')}\n"
        f"Allergy Information:\n{chr(10).join(allergy_lines) if allergy_lines else 'None'}\n"
        f"Other Additional Allergy: {text_field(data, 'otherAllergy', 'None')}\n\n"
        f"Order Summary Language: {language}"
    )
    return [{"text": text}]


def ask_model(content):
    response = bedrock.converse(
        modelId=MODEL_ID,
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{"role": "user", "content": content}],
        inferenceConfig={"maxTokens": 1024},
    )
    blocks = response["output"]["message"]["content"]
    return "".join(block["text"] for block in blocks if "text" in block).strip()


def lambda_handler(event, context):
    try:
        data = parse_body(event)
        text = ask_model(build_content(data))
        if not text:
            logger.error("Model returned no text")
            return respond(502, {"message": "The AI model returned an empty answer. Please try again."})
        return respond(200, {"text": text})
    except BadRequest as err:
        return respond(400, {"message": str(err)})
    except ClientError as err:
        code = err.response.get("Error", {}).get("Code", "")
        logger.error("Bedrock ClientError code=%s detail=%s", code, err)
        if code in ("ThrottlingException", "TooManyRequestsException", "ServiceQuotaExceededException"):
            return respond(429, {"message": "The AI service is busy. Please try again in a moment."})
        if code == "ModelTimeoutException":
            return respond(504, {"message": "The AI model took too long to answer. Please try again."})
        if code == "ValidationException":
            return respond(400, {"message": "The AI model could not process this input. Try shorter text."})
        return respond(502, {"message": "The AI model could not complete the request. Please try again."})
    except (ReadTimeoutError, ConnectTimeoutError):
        logger.exception("Bedrock call timed out")
        return respond(504, {"message": "The AI model took too long to answer. Please try again."})
    except BotoCoreError:
        logger.exception("Bedrock call failed")
        return respond(502, {"message": "The AI model could not complete the request. Please try again."})
    except Exception:
        logger.exception("Unexpected error")
        return respond(500, {"message": "Something went wrong. Please try again."})
