from .models import Offer, Theater

def site(request):
    """City selector data for every page, including Django's built-in auth pages."""
    if "city" in request.GET and hasattr(request, "session"):
        request.session["city"] = request.GET["city"]
    try:                                                       # movie-specific offers -> ribbon on that movie's poster
        promos = {o.movie_id: o.badge for o in Offer.active().filter(movie__isnull=False).order_by("value")}
    except Exception:
        promos = {}
    return {"promos": promos, "city": request.session.get("city", "") if hasattr(request, "session") else "",
            "cities": Theater.objects.order_by("city").values_list("city", flat=True).distinct()}
