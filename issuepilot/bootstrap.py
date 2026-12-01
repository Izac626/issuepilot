"""조립 지점(composition root). 어댑터를 골라 유스케이스에 꽂는 유일한 곳."""
from __future__ import annotations

from .adapters.outbound.anthropic_analyst import AnthropicCodeAnalyst
from .adapters.outbound.anthropic_classifier import AnthropicClassifier
from .adapters.outbound.anthropic_summarizer import AnthropicReportSummarizer
from .adapters.outbound.fastembed_embedder import FastEmbedEmbedder
from .adapters.outbound.github_code import GitHubCodeReader
from .adapters.outbound.github_history import GitHubContributionHistory
from .adapters.outbound.github_tracker import GitHubIssueTracker
from .adapters.outbound.jsonl_log import JsonlResultLog
from .application.assignment import HistoryAssigneeRecommender
from .application.inspection import TwoStepCodeInspector
from .application.ports import IssueCatalog
from .application.similarity import EmbeddingSimilarityFinder
from .application.triage import TriageIssue
from .application.weekly import WeeklyReport
from .config import Settings, load_settings
from .domain.limits import RunLimits


def build_classifier(settings: Settings | None = None) -> AnthropicClassifier:
    settings = settings or load_settings()
    if not settings.has_api_key:
        raise SystemExit("ANTHROPIC_API_KEY가 없습니다. Actions에서는 anthropic-api-key 입력에 Secret을 넘겼는지, "
                         "로컬에서는 .env 파일에 키가 있는지 확인하세요.")
    return AnthropicClassifier(settings)


def build_finder(catalog: IssueCatalog, settings: Settings | None = None) -> EmbeddingSimilarityFinder:
    settings = settings or load_settings()
    return EmbeddingSimilarityFinder(
        catalog, FastEmbedEmbedder(settings.embed_model, settings.embed_cache_dir),
        top_k=settings.similar_top_k, min_similarity=settings.similar_min_similarity,
        pool_size=settings.similar_pool_size)


def build_recommender(tracker: GitHubIssueTracker) -> HistoryAssigneeRecommender:
    return HistoryAssigneeRecommender(GitHubContributionHistory(tracker.repo))


def build_inspector(tracker: GitHubIssueTracker, settings: Settings) -> TwoStepCodeInspector | None:
    """설치한 사람이 켰을 때만 만든다. 켜면 소스 코드 일부가 LLM API로 전송된다."""
    if not settings.inspect_code:
        return None
    return TwoStepCodeInspector(GitHubCodeReader(tracker.repo), AnthropicCodeAnalyst(settings))


def build_triage(repo_name: str, settings: Settings | None = None) -> TriageIssue:
    settings = settings or load_settings()
    tracker = GitHubIssueTracker.connect(repo_name)
    return TriageIssue(
        tracker=tracker,
        classifier=build_classifier(settings),
        finder=build_finder(tracker, settings),
        recommender=build_recommender(tracker),
        result_log=JsonlResultLog(settings.log_path),
        inspector=build_inspector(tracker, settings),
        meter=tracker,
        limits=RunLimits(settings.max_runs_per_hour, settings.max_issues_per_author_per_day),
    )


def build_weekly_report(repo_name: str, settings: Settings | None = None) -> WeeklyReport:
    settings = settings or load_settings()
    tracker = GitHubIssueTracker.connect(repo_name)
    summarizer = AnthropicReportSummarizer(settings) if settings.has_api_key else None
    return WeeklyReport(source=tracker, publisher=tracker, summarizer=summarizer, model=settings.model)
