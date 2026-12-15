"""A stand-in for the AI in classification tests.

It embeds by the words of a text, so texts that share words are near, and
classifies rows by words, recording everything it was sent.
"""

import hashlib
import json
import math
import re

from app.core.ai.models.responses import (
    InstallmentMatch,
    InstallmentMatchResponse,
    RowClassification,
    RowClassificationResponse,
    TokenUsage,
)

DIMENSIONS = 1536


def embedding(text):
    vector = [0.0] * DIMENSIONS
    # Never all zeros: an empty text still has a direction
    vector[0] = 0.1
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        digest = hashlib.md5(word.encode()).digest()
        vector[1 + int.from_bytes(digest[:4], "big") % (DIMENSIONS - 1)] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector]


class FakeAI:
    def __init__(self, answers=None, fail=False, installments=None):
        # A word in the description -> RowClassification fields (no index)
        self.answers = answers or {}
        self.fail = fail
        # A word in the description -> InstallmentMatch fields (no index)
        self.installments = installments or {}
        # What each match_installments call was sent: (rows, context)
        self.installment_calls = []
        self.calls = []
        self.embedded = []
        # What was asked of each classify call: (model, reasoning_effort)
        self.asked = []

    async def embed(self, texts, model):
        self.embedded.append(list(texts))
        return [embedding(text) for text in texts]

    async def classify_rows(self, rows, context, model=None, reasoning_effort=None):
        self.calls.append(([json.loads(row) for row in rows], context))
        self.asked.append((model, reasoning_effort))
        if self.fail:
            return RowClassificationResponse(
                provider="fake", model="fake-1", success=False, error="down"
            )
        answers = []
        for i, row in enumerate(rows):
            description = json.loads(row)["description"].lower()
            for word, fields in self.answers.items():
                if word in description:
                    answers.append(RowClassification(index=i, **fields))
                    break
        # 100 tokens in and 10 out per row, 2 of them reasoning
        usage = TokenUsage(
            input_tokens=100 * len(rows),
            cached_input_tokens=50,
            output_tokens=10 * len(rows),
            reasoning_tokens=2 * len(rows),
        )
        return RowClassificationResponse(
            provider="fake", model="fake-1", success=True, rows=answers, usage=usage
        )

    async def match_installments(
        self, rows, context, model=None, reasoning_effort=None
    ):
        self.installment_calls.append(([json.loads(row) for row in rows], context))
        if self.fail:
            return InstallmentMatchResponse(
                provider="fake", model="fake-1", success=False, error="down"
            )
        matches = []
        for i, row in enumerate(rows):
            description = json.loads(row)["description"].lower()
            for word, fields in self.installments.items():
                if word in description:
                    matches.append(InstallmentMatch(index=i, **fields))
                    break
        return InstallmentMatchResponse(
            provider="fake", model="fake-1", success=True, rows=matches
        )

    @property
    def sent(self):
        """Every row sent to classify, as the AI saw it."""
        return [row for rows, _ in self.calls for row in rows]


def answer(category=None, confidence="high", vendor=None, **more):
    return dict(
        vendor=vendor,
        category=category,
        group=more.pop("group", None),
        confidence=confidence,
        followed=more.pop("followed", None),
        reason=more.pop("reason", f"Reads as {category}"),
    )


def installment(number, count, plan=None, name=None, reason="Reads as an installment"):
    return dict(number=number, count=count, plan=plan, name=name, reason=reason)
