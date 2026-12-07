"""Widget: Detected Dish Name and Ingredients  (POST /detected-dish)

Uses: Upload Dish Photo (optional file), Correction (optional text).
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
MAX_FILE_BYTES = 3 * 1024 * 1024  # 3 MB

# Converse "image" and "document" block formats.
IMAGE_FORMATS = {"png", "jpeg", "gif", "webp"}
DOCUMENT_FORMATS = {"pdf", "csv", "doc", "docx", "xls", "xlsx", "html", "txt", "md"}

# Fail before the Lambda timeout (25 s) so the browser gets a clean JSON message.
bedrock = boto3.client(
    "bedrock-runtime",
    config=Config(connect_timeout=5, read_timeout=20, retries={"mode": "standard", "max_attempts": 1}),
)

SYSTEM_PROMPT = """You are a culinary expert analyzing a photo of a dish. Examine its colors, textures, shapes, garnishes, sauces, and plating style to identify the most likely dish name and every visible ingredient.

Be as precise and specific as possible.

Respond in this exact format:

Dish Name: <name>

Followed by a bulleted list of all visually identifiable ingredients, including garnishes and sauces.

If no photo is available, respond with Dish Name: Unknown and note that no photo was provided."""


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


def file_block(data):
    """Turn the optional {"format", "data"} file into a Converse content block."""
    upload = data.get("file")
    if not upload:
        return None
    if not isinstance(upload, dict):
        raise BadRequest("'file' must be an object with 'format' and 'data'.")
    fmt = upload.get("format")
    b64 = upload.get("data")
    if not isinstance(fmt, str) or not isinstance(b64, str):
        raise BadRequest("'file' must contain 'format' and 'data' as text.")
    fmt = fmt.lower()
    if fmt not in IMAGE_FORMATS and fmt not in DOCUMENT_FORMATS:
        raise BadRequest("This file type is not supported.")
    # Check the encoded size first so a huge payload is never decoded.
    if len(b64) > (MAX_FILE_BYTES * 4) // 3 + 8:
        raise BadRequest("The file is too large (maximum 3 MB).")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise BadRequest("The file could not be read.")
    if len(raw) > MAX_FILE_BYTES:
        raise BadRequest("The file is too large (maximum 3 MB).")
    if not raw:
        raise BadRequest("The file is empty.")
    if fmt in IMAGE_FORMATS:
        return {"image": {"format": fmt, "source": {"bytes": raw}}}
    # A fixed, safe document name avoids user-controlled text in the model context.
    return {"document": {"format": fmt, "name": "dish-document", "source": {"bytes": raw}}}


def build_content(data):
    correction = text_field(data, "correction")
    content = []
    block = file_block(data)
    if block:
        content.append(block)
    photo_line = "Upload Dish Photo: attached above." if block else "Upload Dish Photo: No photo provided."
    content.append(
        {"text": f"{photo_line}\n\nCorrection:\n{correction if correction else 'Not provided.'}"}
    )
    return content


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
            return respond(400, {"message": "The AI model could not process this input. Try a different file or shorter text."})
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
