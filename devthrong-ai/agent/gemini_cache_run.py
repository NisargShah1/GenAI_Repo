import os
import time

from google import genai
from google.genai import types
from datetime import datetime
from zoneinfo import ZoneInfo


# ============================================================
# CONFIGURATION
# ============================================================

PROJECT_ID = os.environ["GOOGLE_CLOUD_PROJECT"]

# Gemini 3.5 Flash is available through the global endpoint.
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "global")

MODEL = "gemini-3.5-flash"


# ============================================================
# VALIDATE SERVICE ACCOUNT
# ============================================================

CREDENTIALS_FILE = os.environ.get(
    "GOOGLE_APPLICATION_CREDENTIALS"
)

if not CREDENTIALS_FILE:
    raise RuntimeError(
        """
GOOGLE_APPLICATION_CREDENTIALS is not configured.

PowerShell example:

$env:GOOGLE_APPLICATION_CREDENTIALS="D:\\path\\service-account.json"
"""
    )

if not os.path.isfile(CREDENTIALS_FILE):
    raise FileNotFoundError(
        f"Service account JSON does not exist:\n{CREDENTIALS_FILE}"
    )


# ============================================================
# CREATE VERTEX AI CLIENT
# ============================================================

client = genai.Client(
    vertexai=True,
    project=PROJECT_ID,
    location=LOCATION,
)


# ============================================================
# SYSTEM INSTRUCTION
# ============================================================

SYSTEM_INSTRUCTION = """
You are a financial data analysis assistant.

Use the financial domain knowledge supplied in the prompt.

Do not invent financial data.

Be precise with financial terminology.

When numerical data is supplied, calculate using that data.

Keep answers concise unless the user asks for more detail.
"""


# ============================================================
# GENERATION CONFIG
#
# AFC IS EXPLICITLY DISABLED.
#
# We don't need tools/function calling for this cache test.
# ============================================================

CONFIG = types.GenerateContentConfig(
    system_instruction=SYSTEM_INSTRUCTION,

    temperature=0.1,

    max_output_tokens=300,

    automatic_function_calling=(
        types.AutomaticFunctionCallingConfig(
            disable=True
        )
    ),
)


# ============================================================
# STATIC FINANCIAL KNOWLEDGE
#
# This represents the type of information you might want
# to keep stable in your real financial chatbot:
#
#   - financial terminology
#   - business rules
#   - tool instructions
#   - schemas
#   - calculation rules
#
# IMPORTANT:
#
# Keep this prefix IDENTICAL across requests when testing
# implicit caching.
# ============================================================

STATIC_KNOWLEDGE = f"""
============================================================
FINANCIAL DOMAIN KNOWLEDGE
============================================================

Revenue:
Revenue represents income generated from normal business
operations before deducting applicable expenses.

Current date: {datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d")}
Current time: {datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%H:%M:%S.%f")[:-3]}
Timezone: Asia/Kolkata (IST)

EBITDA:
EBITDA means Earnings Before Interest, Taxes, Depreciation
and Amortization.

EBIT:
EBIT means Earnings Before Interest and Taxes.

Operating Income:
Operating income represents profit generated from normal
operations after operating expenses.

Net Income:
Net income represents profit remaining after applicable
expenses, interest, taxes and other deductions.

Gross Margin:

    Gross Margin =
    (Revenue - Cost of Goods Sold) / Revenue

Operating Margin:

    Operating Margin =
    Operating Income / Revenue

Net Margin:

    Net Margin =
    Net Income / Revenue

Free Cash Flow:

    Free Cash Flow =
    Operating Cash Flow - Capital Expenditure

EPS:
Earnings Per Share represents earnings attributable to each
outstanding common share.

P/E:
Price-to-Earnings ratio compares share price with earnings
per share.

P/B:
Price-to-Book ratio compares market value with accounting
book value.

ROE:
Return on Equity measures profitability relative to
shareholders' equity.

ROA:
Return on Assets measures profitability relative to assets.

Debt-to-Equity:
Debt-to-Equity compares debt with shareholders' equity.

Current Ratio:

    Current Ratio =
    Current Assets / Current Liabilities

Working Capital:

    Working Capital =
    Current Assets - Current Liabilities

Enterprise Value:

    Enterprise Value =
    Market Capitalization
    + Debt
    + Preferred Equity
    + Minority Interest
    - Cash

Equity Value:
Equity value generally represents the value attributable
to common shareholders.

EV/EBITDA:
EV/EBITDA compares Enterprise Value with EBITDA.

Bond:
A bond is a debt instrument through which an issuer borrows
money from investors.

Coupon:
Coupon is the stated interest rate of a bond relative to
its face value.

Face Value:
Face value is the principal amount of a bond.

Yield:
Yield represents income or return relative to investment
value.

Yield to Maturity:
YTM is an annualized return estimate if a bond is held until
maturity under the assumptions of the calculation.

Duration:
Duration measures sensitivity of a bond price to changes
in interest rates.

Modified Duration:
Modified duration approximates percentage bond-price
sensitivity to yield changes.

Convexity:
Convexity measures the curvature in the relationship
between bond prices and yields.

Credit Spread:
Credit spread is the difference between a credit instrument
yield and an appropriate benchmark yield.

Basis Point:
1 basis point = 0.01 percentage point.

100 basis points = 1 percentage point.

Market Capitalization:

    Market Capitalization =
    Share Price * Outstanding Shares

Liquidity:
Liquidity represents how easily an asset can be bought or
sold without materially affecting its price.

Credit Risk:
Credit risk is the risk that a counterparty fails to meet
financial obligations.

Market Risk:
Market risk arises from changes in market variables such as
interest rates, equity prices, FX rates and commodities.

Liquidity Risk:
Liquidity risk is the risk that an entity cannot meet
obligations or transact efficiently without significant cost.

Operational Risk:
Operational risk arises from failures in processes, people,
systems or external events.

VaR:
Value at Risk estimates a loss threshold over a specified
time horizon and confidence level.

Expected Shortfall:
Expected Shortfall estimates average loss beyond a specified
VaR threshold.

Volatility:
Volatility measures variation in asset prices or returns.

Beta:
Beta measures sensitivity of an asset to movements in a
benchmark.

Alpha:
Alpha represents excess performance relative to a benchmark.

Sharpe Ratio:
Sharpe ratio measures excess return relative to volatility.

Derivative:
A derivative is a financial contract whose value depends on
an underlying asset, rate, index or other variable.

Forward:
A forward is an agreement to transact an underlying asset
at a future date at an agreed price.

Future:
A future is a standardized exchange-traded contract for a
future transaction.

Option:
An option gives the holder the right, but generally not the
obligation, to transact according to specified terms.

Call Option:
A call option generally gives the right to buy an underlying.

Put Option:
A put option generally gives the right to sell an underlying.

Strike Price:
The strike price is the price specified in an option contract.

Premium:
Option premium is the price paid by the option buyer.

Swap:
A swap is a derivative agreement in which counterparties
exchange specified cash flows.

Interest Rate Swap:
An interest rate swap commonly exchanges fixed and floating
interest payments based on a notional amount.

FX:
FX means foreign exchange.

Spot FX:
Spot FX refers to the current exchange rate for near-term
currency settlement.

Forward FX:
Forward FX involves agreeing today on an exchange rate for
future settlement.

Portfolio:
A portfolio is a collection of financial assets or positions.

Position:
A position represents an exposure held in a financial
instrument or asset.

Long Position:
A long position generally benefits when the underlying asset
increases in value.

Short Position:
A short position generally benefits when the underlying asset
decreases in value.

Hedging:
Hedging involves positions intended to reduce unwanted risk.

Counterparty:
A counterparty is another party involved in a transaction.

Exposure:
Exposure represents an amount potentially subject to
financial gain or loss.

Scenario Analysis:
Scenario analysis evaluates outcomes under different
assumed future conditions.

Stress Testing:
Stress testing evaluates financial outcomes under specified
adverse scenarios.

Correlation:
Correlation measures the degree to which two variables move
together.

Covariance:
Covariance measures joint variability between variables.

Standard Deviation:
Standard deviation measures dispersion around the mean.

Time Series:
A time series is a sequence of observations indexed by time.

Benchmark:
A benchmark is a reference index or measure used to evaluate
performance.

IMPORTANT INTERPRETATION RULES:

1. Do not confuse EBITDA with EBIT.
2. Do not confuse enterprise value with equity value.
3. Do not confuse accounting profit with cash flow.
4. Identify units such as USD, INR, millions and billions.
5. Identify percentages versus basis points.
6. Use supplied numerical data instead of inventing data.
7. Explain formulas when they materially affect the answer.
8. Distinguish accounting definitions from market definitions.
9. Distinguish market risk from credit risk.
10. Distinguish portfolio exposure from position value.

This is reusable static financial context.
"""


# ============================================================
# MAKE STATIC PREFIX LARGE
#
# We intentionally repeat the knowledge to make the common
# prefix large enough for the implicit-cache experiment.
#
# You can REMOVE this repetition in your real application.
# ============================================================

STATIC_KNOWLEDGE = STATIC_KNOWLEDGE * 4


# ============================================================
# TOKEN USAGE HELPER
# ============================================================

def print_usage(response, label):

    usage = response.usage_metadata

    if usage is None:
        print("\nNo usage metadata returned.")
        return None

    input_tokens = (
        getattr(
            usage,
            "prompt_token_count",
            0
        ) or 0
    )

    cached_tokens = (
        getattr(
            usage,
            "cached_content_token_count",
            0
        ) or 0
    )

    output_tokens = (
        getattr(
            usage,
            "candidates_token_count",
            0
        ) or 0
    )

    total_tokens = (
        getattr(
            usage,
            "total_token_count",
            0
        ) or 0
    )

    thoughts_tokens = (
        getattr(
            usage,
            "thoughts_token_count",
            0
        ) or 0
    )

    tool_tokens = (
        getattr(
            usage,
            "tool_use_prompt_token_count",
            0
        ) or 0
    )

    non_cached_tokens = max(
        input_tokens - cached_tokens,
        0
    )

    print()
    print("=" * 75)
    print(label)
    print("=" * 75)

    print(f"Input tokens             : {input_tokens:,}")
    print(f"Cached input tokens      : {cached_tokens:,}")
    print(f"Non-cached input tokens  : {non_cached_tokens:,}")
    print(f"Output tokens            : {output_tokens:,}")
    print(f"Thought tokens           : {thoughts_tokens:,}")
    print(f"Tool-use tokens          : {tool_tokens:,}")
    print(f"Total tokens             : {total_tokens:,}")

    if cached_tokens > 0 and input_tokens > 0:

        cache_percentage = (
            cached_tokens /
            input_tokens *
            100
        )

        print(
            f"Cache HIT                : YES "
            f"({cache_percentage:.2f}% input cached)"
        )

    else:

        print("Cache HIT                : NO")

    print("=" * 75)

    return {
        "input": input_tokens,
        "cached": cached_tokens,
        "non_cached": non_cached_tokens,
        "output": output_tokens,
        "thoughts": thoughts_tokens,
        "tool_use": tool_tokens,
        "total": total_tokens,
    }


# ============================================================
# SCENARIO 1
#
# SINGLE REQUEST
# ============================================================

def scenario_single_request():

    print()
    print("#" * 80)
    print("SCENARIO 1 - SINGLE REQUEST")
    print("#" * 80)

    prompt = f"""
{STATIC_KNOWLEDGE}

USER QUESTION:

What is the difference between EBITDA and EBIT?

Give the formulas and explain the difference in simple terms.
"""

    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=CONFIG,
    )

    print("\nMODEL RESPONSE:")
    print(response.text)

    return print_usage(
        response,
        "SCENARIO 1"
    )


# ============================================================
# SCENARIO 2
#
# SAME STATIC CONTEXT
# DIFFERENT QUESTIONS
#
# This is the important implicit caching test.
# ============================================================

def scenario_repeated_prefix():

    print()
    print("#" * 80)
    print("SCENARIO 2 - REPEATED STATIC PREFIX")
    print("#" * 80)

    questions = [

        "What is EBITDA?",

        "How is EBITDA different from EBIT?",

        "What is EV/EBITDA?",

        "What is the difference between enterprise value and equity value?",

    ]

    results = []

    for index, question in enumerate(
        questions,
        start=1
    ):

        prompt = f"""
{STATIC_KNOWLEDGE}

USER QUESTION:

{question}
"""

        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=CONFIG,
        )

        print()
        print(f"QUESTION {index}: {question}")

        print("\nMODEL RESPONSE:")
        print(response.text)

        usage = print_usage(
            response,
            f"SCENARIO 2 - REQUEST {index}"
        )

        results.append(usage)

        # Not required for caching.
        # Just makes the experiment easier to inspect.
        time.sleep(1)


    print()
    print("#" * 80)
    print("SCENARIO 2 - CACHE SUMMARY")
    print("#" * 80)

    for index, usage in enumerate(
        results,
        start=1
    ):

        print(
            f"Request {index}: "
            f"input={usage['input']:,}, "
            f"cached={usage['cached']:,}, "
            f"non_cached={usage['non_cached']:,}, "
            f"output={usage['output']:,}, "
            f"total={usage['total']:,}"
        )


# ============================================================
# SCENARIO 3
#
# CONVERSATION WITH HISTORY
# ============================================================

def scenario_conversation_history():

    print()
    print("#" * 80)
    print("SCENARIO 3 - CONVERSATION WITH HISTORY")
    print("#" * 80)

    history = [

        types.Content(
            role="user",
            parts=[
                types.Part(
                    text=f"""
{STATIC_KNOWLEDGE}

Explain EBITDA.
"""
                )
            ],
        ),

        types.Content(
            role="model",
            parts=[
                types.Part(
                    text=(
                        "EBITDA means Earnings Before Interest, "
                        "Taxes, Depreciation and Amortization. "
                        "It is commonly used to evaluate "
                        "operating profitability before these items."
                    )
                )
            ],
        ),
    ]

    chat = client.chats.create(
        model=MODEL,
        history=history,
        config=CONFIG,
    )


    # --------------------------------------------------------
    # Conversation request 1
    # --------------------------------------------------------

    response1 = chat.send_message(
        "How is EBITDA different from EBIT?"
    )

    print("\nCONVERSATION REQUEST 1:")
    
    print(response1.text)

    usage1 = print_usage(
        response1,
        "SCENARIO 3 - REQUEST 1"
    )


    time.sleep(1)


    # --------------------------------------------------------
    # Conversation request 2
    # --------------------------------------------------------

    response2 = chat.send_message(
        "Which one is generally better for comparing "
        "operating performance?"
    )

    print("\nCONVERSATION REQUEST 2:")
    print(response2.text)

    usage2 = print_usage(
        response2,
        "SCENARIO 3 - REQUEST 2"
    )


    print()
    print("#" * 80)
    print("SCENARIO 3 - SUMMARY")
    print("#" * 80)

    print(
        f"Request 1 cached tokens : "
        f"{usage1['cached']:,}"
    )

    print(
        f"Request 2 cached tokens : "
        f"{usage2['cached']:,}"
    )


# ============================================================
# SCENARIO 4
#
# STATIC CONTEXT + DYNAMIC CONTEXT
#
# THIS IS THE PATTERN MOST RELEVANT TO YOUR FINANCIAL CHATBOT
# ============================================================

def scenario_dynamic_context():

    print()
    print("#" * 80)
    print("SCENARIO 4 - STATIC + DYNAMIC CONTEXT")
    print("#" * 80)


    # --------------------------------------------------------
    # Request 1 dynamic data
    # --------------------------------------------------------

    dynamic_data_1 = """
============================================================
CURRENT PORTFOLIO DATA
============================================================

Portfolio: Growth Fund

AAPL
Quantity: 100
Price: 215.40 USD
Market Value: 21,540 USD

MSFT
Quantity: 50
Price: 511.20 USD
Market Value: 25,560 USD

NVDA
Quantity: 80
Price: 181.50 USD
Market Value: 14,520 USD
"""


    prompt1 = f"""
{STATIC_KNOWLEDGE}

{dynamic_data_1}

USER QUESTION:

What is the total market value of this portfolio?
"""


    response1 = client.models.generate_content(
        model=MODEL,
        contents=prompt1,
        config=CONFIG,
    )


    print("\nREQUEST 1:")
    print(response1.text)

    usage1 = print_usage(
        response1,
        "SCENARIO 4 - REQUEST 1"
    )


    # --------------------------------------------------------
    # Request 2
    #
    # STATIC KNOWLEDGE IS IDENTICAL.
    #
    # ONLY DYNAMIC DATA CHANGES.
    # --------------------------------------------------------

    dynamic_data_2 = """
============================================================
CURRENT PORTFOLIO DATA
============================================================

Portfolio: Income Fund

AAPL
Quantity: 40
Price: 215.40 USD
Market Value: 8,616 USD

MSFT
Quantity: 30
Price: 511.20 USD
Market Value: 15,336 USD

NVDA
Quantity: 20
Price: 181.50 USD
Market Value: 3,630 USD
"""


    time.sleep(1)


    prompt2 = f"""
{STATIC_KNOWLEDGE}

{dynamic_data_2}

USER QUESTION:

What is the total market value of this portfolio?
"""


    response2 = client.models.generate_content(
        model=MODEL,
        contents=prompt2,
        config=CONFIG,
    )


    print("\nREQUEST 2:")
    print(response2.text)

    usage2 = print_usage(
        response2,
        "SCENARIO 4 - REQUEST 2"
    )


    print()
    print("#" * 80)
    print("SCENARIO 4 - CACHE SUMMARY")
    print("#" * 80)

    print(
        f"Request 1:"
        f" input={usage1['input']:,}"
        f" cached={usage1['cached']:,}"
        f" output={usage1['output']:,}"
        f" total={usage1['total']:,}"
    )

    print(
        f"Request 2:"
        f" input={usage2['input']:,}"
        f" cached={usage2['cached']:,}"
        f" output={usage2['output']:,}"
        f" total={usage2['total']:,}"
    )


    if usage2["cached"] > 0:

        print()
        print(
            "SUCCESS: Request 2 reused cached content."
        )

    else:

        print()
        print(
            "No implicit cache hit was reported for Request 2."
        )


def scenario_real_chat_conversation():

    print()
    print("#" * 80)
    print("SCENARIO - REAL CHAT APPLICATION CONVERSATION")
    print("#" * 80)
    

    # --------------------------------------------------------
    # STATIC CONTEXT
    #
    # This stays the same for the entire conversation.
    # In a real application this could be:
    #
    # - financial terminology
    # - business rules
    # - tool descriptions
    # - calculation rules
    # - agent instructions
    # --------------------------------------------------------

    static_context = f"""
{STATIC_KNOWLEDGE}

You are a financial analysis assistant.

Use the financial knowledge above when answering questions.

Do not invent financial data.

When calculations are required, show the calculation.

Always distinguish between:
- accounting metrics
- market metrics
- valuation metrics
- risk metrics
"""

    # --------------------------------------------------------
    # CREATE CHAT
    # --------------------------------------------------------

    chat = client.chats.create(
        model=MODEL,
        config=CONFIG,
    )

    # --------------------------------------------------------
    # USER QUESTIONS
    #
    # These simulate what a real user would type.
    # --------------------------------------------------------

    questions = [

        "What is EBITDA?",

        "How is it different from EBIT?",

        "If a company has revenue of $100 million and "
        "EBITDA of $25 million, what is its EBITDA margin?",

        "Now assume depreciation is $5 million. "
        "What would the EBIT margin be?",

        "If enterprise value is $300 million, "
        "what is the EV/EBITDA ratio?",

        "Is that EV/EBITDA considered high or low?",

    ]

    results = []

    # --------------------------------------------------------
    # CHAT LOOP
    # --------------------------------------------------------

    for turn, question in enumerate(
        questions,
        start=1
    ):

        print()
        print()
        print("#" * 80)
        print(f"CHAT TURN {turn}")
        print("#" * 80)

        print()
        print("USER:")
        print(question)
        # ----------------------------------------------------
        # IMPORTANT
        #
        # Static context is included on every request.
        #
        # The Chat object automatically maintains the
        # previous conversation history.
        #
        # So the actual context sent to Gemini becomes:
        #
        # STATIC
        # + previous user messages
        # + previous model responses
        # + current question
        #
        # ----------------------------------------------------

        prompt = f"""
        Current time: {datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%H:%M:%S.%f")[:-3]}
{static_context}

CURRENT USER QUESTION:

{question}
"""
        print(f"prompt: {prompt}")
        #time.sleep(2 * 60)
        response = chat.send_message(prompt)

        print()
        print("ASSISTANT:")
        print(response.text)

        # ----------------------------------------------------
        # TOKEN USAGE
        # ----------------------------------------------------

        usage = print_usage(
            response,
            f"CHAT TURN {turn}"
        )

        results.append(
            {
                "turn": turn,
                "question": question,
                "usage": usage,
            }
        )

        # ----------------------------------------------------
        # Small delay so the output is easy to inspect.
        #
        # You can remove this in the real test.
        # ----------------------------------------------------

        time.sleep(0.5)

    # ========================================================
    # FINAL SUMMARY
    # ========================================================

    print()
    print()
    print("=" * 80)
    print("CHAT CONVERSATION CACHE SUMMARY")
    print("=" * 80)

    print()

    print(
        f"{'Turn':<8}"
        f"{'Input':>12}"
        f"{'Cached':>12}"
        f"{'NonCached':>14}"
        f"{'Output':>12}"
        f"{'Total':>12}"
    )

    print("-" * 80)

    for result in results:

        usage = result["usage"]

        print(
            f"{result['turn']:<8}"
            f"{usage['input']:>12,}"
            f"{usage['cached']:>12,}"
            f"{usage['non_cached']:>14,}"
            f"{usage['output']:>12,}"
            f"{usage['total']:>12,}"
        )

# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    print()
    print("=" * 80)
    print("GEMINI 3.5 FLASH - VERTEX AI IMPLICIT CACHE TEST")
    print("=" * 80)

    print()
    print(f"Project       : {PROJECT_ID}")
    print(f"Location      : {LOCATION}")
    print(f"Model         : {MODEL}")
    print(f"Credentials   : {CREDENTIALS_FILE}")

    print()
    print(
        "Testing Vertex AI connection..."
    )


    # ========================================================
    # SIMPLE CONNECTIVITY TEST
    # ========================================================

    try:

        test_response = client.models.generate_content(
            model=MODEL,
            contents="Say OK.",
            config=CONFIG,
        )

        print(
            f"Vertex AI connection: {test_response.text}"
        )

        print_usage(
            test_response,
            "CONNECTIVITY TEST"
        )

    except Exception as e:

        print()
        print("=" * 80)
        print("VERTEX AI CONNECTION FAILED")
        print("=" * 80)

        print(type(e).__name__)
        print(str(e))

        print()
        print("Check:")
        print("1. Service-account JSON")
        print("2. GOOGLE_CLOUD_PROJECT")
        print("3. GOOGLE_CLOUD_LOCATION")
        print("4. Vertex AI API enabled")
        print("5. Service account permissions")
        print("6. Gemini 3.5 Flash availability")

        raise


    # ========================================================
    # CACHE TESTS
    # ========================================================

    #scenario_single_request()

    #scenario_repeated_prefix()

    #scenario_conversation_history()

    #scenario_dynamic_context()
    
    scenario_real_chat_conversation()

    print()
    print("=" * 80)
    print("ALL TESTS COMPLETED")
    print("=" * 80)