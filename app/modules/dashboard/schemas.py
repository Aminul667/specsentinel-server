from app.shared.schemas import ApiModel


class SpecStatusCounts(ApiModel):
    """Specifications by where their latest version stands."""

    not_started: int
    draft: int
    in_review: int
    changes_requested: int
    approved: int


class DashboardSummary(ApiModel):
    """Your own numbers for the dashboard: only what you can see."""

    projects: int
    specifications: SpecStatusCounts
    reviews_waiting: int  # versions waiting for your review
    open_mentions: int  # open comment threads you're @mentioned in
    programming: int  # approved versions you're a programmer on
