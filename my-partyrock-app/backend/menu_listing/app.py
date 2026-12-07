"""Widget: Menu Listing  (POST /menu-listing)

Uses: Detected Dish Name and Ingredients, Correction.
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

# Fail before the Lambda timeout (25 s) so the browser gets a clean JSON message.
bedrock = boto3.client(
    "bedrock-runtime",
    config=Config(connect_timeout=5, read_timeout=20, retries={"mode": "standard", "max_attempts": 1}),
)

SYSTEM_PROMPT = """You are a creative menu writer for a restaurant. Use @Detected Dish Name and Ingredients to create an appetizing menu listing.

If @Correction is provided, treat it as the accurate source of truth and correct or override the detected information.

Format the output with:
- A bolded dish name.
- A mouth-watering description of one to two sentences.
- A clear bulleted list of ingredients.

Write the entire output in English."""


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


def text_field(data, name):
    value = data.get(name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise BadRequest(f"'{name}' must be text.")
    value = value.strip()
    if len(value) > MAX_TEXT_CHARS:
        raise BadRequest(f"'{name}' is too long (maximum {MAX_TEXT_CHARS} characters).")
    return value


def build_content(data):
    detected = text_field(data, "detected")
    correction = text_field(data, "correction")
    if not detected and not correction:
        raise BadRequest("Provide the detected dish or a correction first.")
    text = (
        f"Detected Dish Name and Ingredients:\n{detected if detected else 'Not available.'}\n\n"
        f"Correction:\n{correction if correction else 'Not provided.'}"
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
