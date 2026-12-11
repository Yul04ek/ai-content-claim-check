# Model access: environment variables, client and one place for model calls.
# Same pattern as the research agent: Gemini through its OpenAI-compatible endpoint.
#   BASE_URL    https://generativelanguage.googleapis.com/v1beta/openai/
#   API_KEY     the Gemini key (in Colab it is read from the secret GEMINI_API_KEY)
#   MODEL_NAME  for example gemini-3.5-flash-lite

import os
import time

try:
    from dotenv import load_dotenv

    load_dotenv()  # reads a local .env file if there is one (never commit it)
except ImportError:
    pass

try:
    import openai
except ImportError:  # the offline tests run without the package
    openai = None

_RETRY_CODES = (429, 500, 502, 503, 504)


class DailyQuotaExhausted(RuntimeError):
    """The daily free quota of the model is used up. Waiting does not help: stop and go on tomorrow."""


def get_env(key: str) -> str:
    result = os.getenv(key)
    if result is None:
        raise ValueError(f"Environment variable {key} not set")
    return result


def get_client():
    if openai is None:
        raise RuntimeError("The package 'openai' is not installed. Run: pip install -r requirements.txt")
    return openai.OpenAI(base_url=get_env("BASE_URL"), api_key=get_env("API_KEY"))


def chat(client, retries: int | None = None, timeout: float | None = None, **kwargs):
    """client.chat.completions.create(**kwargs) with a timeout, waiting and retrying.

    Waits and tries again on 429 (rate limit) and 5xx (model overloaded) and on timeouts.
    Stops at once when the DAILY free quota is used up, because waiting does not help.
    Every try is one request of the daily quota (a 503 may be counted too): set CLAIM_CHECK_RETRIES=1 to spend little.
    """
    if retries is None:
        retries = int(os.getenv("CLAIM_CHECK_RETRIES", "5"))
    if timeout is None:  # slow models that think long need more than 90 s: set CLAIM_CHECK_TIMEOUT (seconds)
        timeout = float(os.getenv("CLAIM_CHECK_TIMEOUT", "90"))
    fast = client.with_options(timeout=timeout, max_retries=0)  # we do the retrying ourselves
    for attempt in range(retries + 1):
        try:
            return fast.chat.completions.create(**kwargs)
        except (openai.APITimeoutError, openai.APIConnectionError) as error:
            if attempt >= retries:
                raise
            wait = 10 * (attempt + 1)
            print(f"No answer ({type(error).__name__}), waiting {wait} s ...")
            time.sleep(wait)
        except openai.APIStatusError as error:
            if error.status_code == 429 and "PerDay" in str(error.body):
                raise DailyQuotaExhausted("Daily quota of the model is used up (429, PerDay).") from error
            if error.status_code in _RETRY_CODES and attempt < retries:
                wait = 20 * (attempt + 1)
                print(f"Model answered {error.status_code}, waiting {wait} s ...")
                time.sleep(wait)
                continue
            raise
