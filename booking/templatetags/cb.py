from datetime import timedelta
from django import template
from django.utils import timezone

register = template.Library()

@register.simple_tag(takes_context=True)
def promo(context, movie):
    """Poster ribbon: the movie's offer badge, else PREMIERE (released in the last 14 days) or COMING SOON."""
    badge = (context.get("promos") or {}).get(movie.id)
    if badge:
        return badge
    today = timezone.localdate()
    if movie.release_date > today:
        return "COMING SOON"
    return "PREMIERE" if today - movie.release_date <= timedelta(days=14) else ""
