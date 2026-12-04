"""Bounds committed before the final graph and its eligible evidence pairs are known."""
from decimal import Decimal
from math import isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .plan import Pricing
from .provider import ModelSettings, TokenUsage

EvaluationMode = Literal['semantic', 'exact_only']
DerivationVersion = Literal['benchmark-v4-pair-derivation-v1']
PAIR_DERIVATION: DerivationVersion = 'benchmark-v4-pair-derivation-v1'
JUDGE_CONTEXT_LIMIT: Literal[1048576] = 1_048_576

JUDGE_MODEL = 'deepseek-v4-pro'
JUDGE_CALL_LIMIT: Literal[71] = 71
PAIR_JUDGE_CALL_LIMIT: Literal[192] = 192
LEGACY_EVIDENCE_CONTRACT: Literal['pcg-semantic-evidence-equivalence'] = 'pcg-semantic-evidence-equivalence'
PAIR_EVIDENCE_CONTRACT: Literal['pcg-semantic-evidence-pair-v2'] = 'pcg-semantic-evidence-pair-v2'
EvidenceContract = Literal['pcg-semantic-evidence-equivalence', 'pcg-semantic-evidence-pair-v2']
ReliabilityPolicy = Literal['semantic-evidence-reliability-v1']
RELIABILITY_POLICY: ReliabilityPolicy = 'semantic-evidence-reliability-v1'
JUDGE_INPUT_LIMIT: Literal[12000] = 12_000
JUDGE_OUTPUT_LIMIT: Literal[4000] = 4_000
AGENT_INPUT_LIMIT: Literal[1048576] = 1_048_576
AGENT_OUTPUT_LIMIT: Literal[8192] = 8_192
PRICING_URL = 'https://api-docs.deepseek.com/quick_start/pricing/'
PRICING_DATE = '2026-11-29'
JUDGE_PRICING = Pricing(model=JUDGE_MODEL, input_per_million=1.32, output_per_million=3.96,
                       cached_input_per_million=.044,
                       source_url=PRICING_URL, retrieved_at=PRICING_DATE)
AGENT_PEAK_PRICING = Pricing(model='deepseek-flash', input_per_million=.30, output_per_million=1.20,
                            cached_input_per_million=.006,
                            source_url=PRICING_URL, retrieved_at=PRICING_DATE)


def flash_peak_pricing(pricing: Pricing | None) -> Pricing:
    published = AGENT_PEAK_PRICING
    pricing = pricing or published
    rates = (pricing.input_per_million, pricing.cached_input_per_million or 0, pricing.output_per_million)
    if pricing.model != published.model or pricing.currency != 'USD' or not all(map(isfinite, rates)):
        raise ValueError('Review pricing must be finite USD rates for DeepSeek Flash')
    return published.model_copy(update={'input_per_million': max(published.input_per_million, *rates[:2]),
                                       'output_per_million': max(published.output_per_million, rates[2])})


def exceeds_provider_limits(usage: TokenUsage, context_tokens: int, output_tokens: int) -> bool:
    output = usage.output_tokens or 0
    return (usage.input_tokens or 0) + output > context_tokens or output > output_tokens


class EvidenceStage(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')
    scorer: EvidenceContract = LEGACY_EVIDENCE_CONTRACT
    reliability_policy: ReliabilityPolicy | None = Field(default=None, exclude_if=lambda value: value is None)
    derivation_version: DerivationVersion | None = Field(default=None, exclude_if=lambda value: value is None)
    judge_context_tokens: Literal[1048576] | None = Field(default=None, exclude_if=lambda value: value is None)
    donor_roots: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)
    prompt_sha256: str
    reference_sha256: str
    settings: ModelSettings
    pricing: Pricing
    reference_kind: Literal['snapshot'] | None = Field(default=None, exclude_if=lambda value: value is None)
    judge_calls: int = Field(default=JUDGE_CALL_LIMIT, ge=0, le=10_000)
    judge_input_tokens: Literal[12000] = JUDGE_INPUT_LIMIT
    judge_output_tokens: Literal[4000] = JUDGE_OUTPUT_LIMIT
    agent_input_tokens: Literal[1048576] = AGENT_INPUT_LIMIT
    agent_output_tokens: Literal[8192] = AGENT_OUTPUT_LIMIT
    agent_peak_pricing: Pricing

    @model_validator(mode='after')
    def check_judge_calls(self) -> 'EvidenceStage':
        expected = PAIR_JUDGE_CALL_LIMIT if self.scorer == PAIR_EVIDENCE_CONTRACT else JUDGE_CALL_LIMIT
        if self.reference_kind == 'snapshot' and (self.reliability_policy != RELIABILITY_POLICY
                                                  or self.derivation_version is not None):
            raise ValueError('Snapshot Evidence requires the pair reliability policy')
        if self.reference_kind is None and self.derivation_version is None and self.judge_calls != expected:
            raise ValueError('Evidence stage call ceiling differs from the scorer contract')
        if self.reliability_policy and self.scorer != PAIR_EVIDENCE_CONTRACT:
            raise ValueError('The reliability policy requires the pair evaluator')
        if self.derivation_version is not None:
            if (self.judge_context_tokens != JUDGE_CONTEXT_LIMIT or self.reliability_policy != RELIABILITY_POLICY
                    or self.settings != ModelSettings(model=JUDGE_MODEL, temperature=0) or self.pricing != JUDGE_PRICING
                    or self.agent_peak_pricing != flash_peak_pricing(self.agent_peak_pricing)):
                raise ValueError('Unified evaluation requires the registered judge settings and peak rates')
        elif self.judge_context_tokens is not None:
            raise ValueError('A provider context ceiling requires the versioned evaluation policy')
        return self

    @property
    def judge_max_usd(self) -> Decimal:
        if self.judge_context_tokens is not None:
            return self.pricing.maximum_context_usd(self.judge_context_tokens, self.judge_output_tokens, self.judge_calls)
        return self.judge_calls * _maximum(self.pricing, self.judge_input_tokens, self.judge_output_tokens)

    def graph_max_usd(self, agent_calls: int, output_tokens: int = AGENT_OUTPUT_LIMIT) -> Decimal:
        if self.derivation_version is not None:
            return self.agent_peak_pricing.maximum_context_usd(self.agent_input_tokens, output_tokens, agent_calls)
        return agent_calls * _maximum(self.agent_peak_pricing, self.agent_input_tokens, self.agent_output_tokens)

    def maximum_usd(self, agent_calls: int, graph_output_tokens: int = AGENT_OUTPUT_LIMIT) -> Decimal:
        return self.judge_max_usd + self.graph_max_usd(agent_calls, graph_output_tokens)


def _maximum(pricing: Pricing, input_tokens: int, output_tokens: int) -> Decimal:
    return (input_tokens * Decimal(str(pricing.input_per_million))
            + output_tokens * Decimal(str(pricing.output_per_million))) / 1_000_000
