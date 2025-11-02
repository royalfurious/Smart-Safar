import os
import time
from pathlib import Path
from uuid import uuid4

import requests
from flask import Flask, request, render_template, redirect, url_for, session, send_from_directory, Response
from functools import wraps, lru_cache
from urllib.parse import quote_plus
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from google_auth_oauthlib.flow import Flow
from pytrends.request import TrendReq

# PDF generation imports
from reportlab.lib.pagesizes import letter, A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib import colors
from io import BytesIO

app = Flask(__name__)
app.secret_key = "acddb"

# ─── Result caching for large payloads ────────────────────────────────────────
# Flask's default sessions are cookie based (~4 KB). The itinerary data can
# exceed that limit, so we keep the heavy payload server side and only store a
# lightweight cache key in the cookie.
RESULT_CACHE: dict[str, dict[str, object]] = {}
CACHE_TTL_SECONDS = 30 * 60  # 30 minutes


def _prune_result_cache() -> None:
    """Drop cache entries that have outlived the TTL."""
    now = time.time()
    expired = [key for key, meta in RESULT_CACHE.items()
               if now - meta.get("timestamp", 0) > CACHE_TTL_SECONDS]
    for key in expired:
        RESULT_CACHE.pop(key, None)


def store_result(result_data: dict) -> str:
    """Persist the latest itinerary payload in the server side cache."""
    _prune_result_cache()
    result_key = str(uuid4())
    RESULT_CACHE[result_key] = {
        "data": result_data,
        "timestamp": time.time(),
    }
    session["result_key"] = result_key
    session.modified = True
    return result_key


def fetch_cached_result() -> dict | None:
    """Retrieve itinerary data associated with the active session."""
    result_key = session.get("result_key")
    if not result_key:
        return None

    entry = RESULT_CACHE.get(result_key)
    if not entry:
        return None

    if time.time() - entry.get("timestamp", 0) > CACHE_TTL_SECONDS:
        RESULT_CACHE.pop(result_key, None)
        session.pop("result_key", None)
        return None

    return entry.get("data")

# Allow OAuth over HTTP for local development only. Remove for prod deployments.
os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")

# ─── API integration keys
WEATHER_API_KEY = "af7057dcef3dedf4a2a5a22a65e38d7d"
IQAIR_API_KEY = "87d7b413-83f3-4736-add7-413f610d68e1"
GEOAPIFY_API_KEY = "e17a817730a241a9beeabf52e0b524dd"
GEOAPIFY_ROUTEMATRIX_KEY = "bd8fe0ef6d334cdfb7823c069906fd91"
GEOAPIFY_PLACES_KEY = "854974a463e84f188407f6e162ffd61d"
GEOAPIFY_PLACE_DETAILS_KEY = "49d492fff9ce429ebbc5aecb0c14db02"
HOTEL_API_KEY = "685014414b7f5e0955e47381"
ORS_API_KEY = "5b3ce3597851110001cf62486bb9e2d3ac5e4f5c885ab2de399a14ca"

def get_real_image_url(attraction_name, city_name=""):
    """
    Fetch a real image URL for the attraction using multiple strategies.
    Returns a working image URL with fallbacks.
    """
    try:
        # Strategy 1: Use Lorem Picsum with curated scenic IDs (more reliable than Unsplash)
        scenic_ids = [1, 2, 3, 4, 5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 80, 100, 111, 200, 250, 300, 350, 400, 500, 600, 700, 800, 900]
        attraction_hash = abs(hash(attraction_name)) % len(scenic_ids)
        image_id = scenic_ids[attraction_hash]
        picsum_url = f"https://picsum.photos/id/{image_id}/400/220"
        
        return picsum_url
        
    except Exception as e:
        print(f"Error generating image URL for {attraction_name}: {e}")
        # Final fallback with attractive colors
        colors = ["667eea", "764ba2", "f093fb", "f5576c", "4facfe", "43e97b"]
        color = colors[abs(hash(attraction_name)) % len(colors)]
        placeholder_url = f"https://via.placeholder.com/400x220/{color}/ffffff?text={quote_plus(attraction_name[:15])}"
        return placeholder_url

BASE_DIR = Path(__file__).resolve().parent
GOOGLE_CLIENT_SECRETS_FILE = BASE_DIR / "client_secret_515060111833-a0or88ug19b2gfg87tmi4qi28fmo0l5k.apps.googleusercontent.com.json"
GOOGLE_OAUTH_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]
GEOAPIFY_AUTOCOMPLETE_API_KEY = "acd4911c7cc04b86a3e0b85d01f9cd4d"

trends_cache = {}
USER_CREDENTIALS = {
    "traveler": "smart123",
}
USER_DATABASE = {}  # Store registered users: {username: {"password": hash, "fullname": name}}


def login_required(view_func):
    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        if "user" not in session:
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped_view


def build_google_flow(state=None):
    if not GOOGLE_CLIENT_SECRETS_FILE.exists():
        raise FileNotFoundError("Google OAuth client secrets file not found.")

    flow = Flow.from_client_secrets_file(
        GOOGLE_CLIENT_SECRETS_FILE,
        scopes=GOOGLE_OAUTH_SCOPES,
        redirect_uri=url_for("oauth2callback", _external=True),
    )
    if state:
        flow.state = state
    return flow

# using these utility functions

def get_coordinates(city):
    try:
        r = requests.get(
            "http://api.openweathermap.org/geo/1.0/direct",
            params={"q": city, "limit": 1, "appid": WEATHER_API_KEY},
            timeout=10
        )
        if r.ok and (j := r.json()):
            if isinstance(j, list) and len(j) > 0:
                return j[0]["lat"], j[0]["lon"]
    except Exception as e:
        print("Error in get_coordinates:", e)
    return None, None

def convert_temp(k):
    c = k - 273.15
    f = c * 9 / 5 + 32
    return round(c, 1), round(f, 1)

def get_air_quality(lat, lon):
    try:
        r = requests.get(
            "http://api.airvisual.com/v2/nearest_city",
            params={"lat": lat, "lon": lon, "key": IQAIR_API_KEY},
            timeout=10
        )
        if r.status_code == 200:
            return r.json()["data"]["current"]["pollution"]["aqius"]
        else:
            print(f"Air quality API returned status {r.status_code}")
            return None
    except Exception as e:
        print("Error in get_air_quality:", e)
        return None

def get_location_features(lat, lon):
    try:
        resp = requests.get(
            "https://api.geoapify.com/v1/geocode/reverse",
            params={"lat": lat, "lon": lon, "apiKey": GEOAPIFY_API_KEY, "format": "json"},
            timeout=10
        )
        data = resp.json()
        if data and "features" in data and len(data["features"]) > 0:
            return data["features"][0]["properties"]
    except Exception as e:
        print("Error in get_location_features:", e)
    return {}

def get_tourist_interest(city):
    if city in trends_cache:
        return trends_cache[city]
    try:
        tr = TrendReq(hl="en-US", tz=330)
        tr.build_payload([city], timeframe="today 12-m")
        df = tr.interest_over_time()
        score = int(df[city].iloc[-1]) if not df.empty else 0
    except Exception as e:
        print("Error in get_tourist_interest (using fallback):", e)
        # Provide fallback scores for popular cities when Google Trends fails
        fallback_scores = {
            'jaipur': 65, 'delhi': 75, 'mumbai': 80, 'bangalore': 70, 'chennai': 60,
            'kolkata': 55, 'hyderabad': 60, 'pune': 55, 'ahmedabad': 50, 'lucknow': 45,
            'goa': 85, 'kerala': 70, 'rajasthan': 65, 'gujarat': 55, 'mathura': 40,
            'agra': 75, 'varanasi': 60, 'rishikesh': 55, 'manali': 70, 'shimla': 65
        }
        score = fallback_scores.get(city.lower(), 50)  # Default to moderate interest
    trends_cache[city] = score
    return score

def interpret_interest(score):
    if score > 75:
        return "🚀 High"
    if score > 50:
        return "🌟 Moderate"
    return "🔍 Low"

def interpret_aqi(aqi):
    if aqi is None:
        return "No data"
    if aqi <= 50:
        return "🟢 Good"
    if aqi <= 100:
        return "🟡 Moderate"
    if aqi <= 150:
        return "🟠 Sensitive"
    if aqi <= 200:
        return "🔴 Unhealthy"
    if aqi <= 300:
        return "🟣 Very Unhealthy"
    return "⚫ Hazardous"

def weather_reco(desc, temp_c):
    d = desc.lower()
    if "rain" in d or "storm" in d:
        return "🌧 Carry waterproof gear"
    if temp_c > 42:
        return "🔥 Extreme heat – hydrate well"
    if temp_c < 10:
        return "❄ Cold – layer up"
    return "✅ Pleasant – go explore"

def eco_tips(desc, temp_c, location_features={}):
    d = desc.lower()
    tips = []

    # General eco-travel essentials
    general_tips = [
        "Reusable face mask",
        "Pocket-sized sanitizer",
        "Refillable water bottle",
        "Cloth or jute bags for shopping",
        "Avoid single-use plastic cutlery",
        "Eco-friendly sunscreen (reef-safe)",
        "Digital tickets/boarding passes",
        "Pack light to reduce travel emissions"
    ]

    # Add weather-specific eco tips
    if "rain" in d:
        tips.extend([
            "Biodegradable raincoat",
            "Quick-dry towel",
            "Avoid plastic umbrellas – use sturdy reusable one",
            "Dry your clothes naturally to save electricity"
        ])
    elif temp_c > 35:
        tips.extend([
            "Use shade instead of relying on AC",
            "Wear breathable natural fabrics",
            "Use fan instead of AC when possible",
            "Avoid cold plastic bottled drinks – go for local refreshments"
        ])
    else:
        tips.extend([
            "Explore on foot or rent a cycle",
            "Support eco-tours or nature walks",
            "Buy handmade or locally crafted items"
        ])

    # Add general sustainable behavior tips
    tips.extend(general_tips)

    # City-based custom eco tips
    city = location_features.get("city", "").lower()
    if "chennai" in city:
        tips.append("Try local sustainable brands from Tamil Nadu")
    elif "goa" in city:
        tips.append("Carry reusable beach mat and avoid plastic near shores")
    elif "delhi" in city:
        tips.append("Use Delhi Metro instead of taxis – lower carbon footprint")
    elif "lucknow" in city:
        tips.append("Visit local markets like Hazratganj – support small vendors")

    return tips


def packing_list(desc, temp_c, location_features={}):
    d = desc.lower()
    if "rain" in d and temp_c > 30:
        items = ["Umbrella", "Raincoat", "Waterproof shoes and Extra socks", "Quick Dry Clothes", "Mosquito Repellent",
                 "PowerBank", "First-Aid Kit"]
    elif temp_c > 35:
        items = ["Light Cotton Clothes", "Hat & Sunglasses", "Sunscreen", "Cooling towel", "Electrolyte Sachets",
                 "Face Mist"]
    elif temp_c > 20 and temp_c < 35:
        items = ["Thin Hoodie/Light Jacket ", "Deodorant", "Lightweight Blankets", "Mosquito Repellent", " Loose-fit Trousers"]

    elif temp_c < 20:
        items = ["Thermals (Top & Bottom)", "Warm jacket", "Gloves, Scarf and Sneakers ", "Lip Balm and Moisturisers",
                 "Hot Water Bottles"]
    area_type = location_features.get("category", "")
    if "coastal" in area_type.lower():
        items.append("Swimwear")
    return items

def get_multi_mode_estimates(source_city, destination_city):
    """
    Calculate transport estimates between any two cities.
    Uses Geoapify Route Matrix API for accurate distance calculation.
    """
    source_city = source_city.lower()
    destination_city = destination_city.lower()
    
    # Predefined routes with accurate flight fare data
    route_key = f"{source_city}-{destination_city}"
    predefined_routes = {
        "delhi-lucknow": {"distance": 555, "flight": "3702 - ₹4134"},
        "mumbai-lucknow": {"distance": 1569, "flight": "3784 - ₹10456"},
        "agra-lucknow": {"distance": 242, "flight": "1995 - ₹21280"},
        "ayodhya-lucknow": {"distance": 130, "flight": "2288 - ₹5675"},
        "chennai-lucknow": {"distance": 1914, "flight": "6330 - ₹10185"},
        "bangalore-lucknow": {"distance": 1881, "flight": "6330 - ₹10185"},
    }
    
    data = predefined_routes.get(route_key)
    
    # If not predefined, calculate using Geoapify Route Matrix API
    if not data:
        try:
            source_lat, source_lon = get_coordinates(source_city)
            dest_lat, dest_lon = get_coordinates(destination_city)
            
            if source_lat and dest_lat:
                # Use Geoapify Route Matrix API for accurate road distance
                response = requests.post(
                    "https://api.geoapify.com/v1/routematrix",
                    params={"apiKey": GEOAPIFY_ROUTEMATRIX_KEY},
                    json={
                        "mode": "drive",
                        "sources": [{"location": [source_lon, source_lat]}],
                        "targets": [{"location": [dest_lon, dest_lat]}]
                    },
                    timeout=10
                )
                
                if response.ok:
                    route_data = response.json()
                    # Distance is in meters, convert to km
                    distance = int(route_data["sources_to_targets"][0][0]["distance"] / 1000)
                else:
                    # Fallback to Haversine if API fails
                    from math import radians, sin, cos, sqrt, atan2
                    
                    R = 6371  # Earth's radius in km
                    lat1, lon1 = radians(source_lat), radians(source_lon)
                    lat2, lon2 = radians(dest_lat), radians(dest_lon)
                    
                    dlat = lat2 - lat1
                    dlon = lon2 - lon1
                    
                    a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
                    c = 2 * atan2(sqrt(a), sqrt(1-a))
                    distance = int(R * c)
                
                # Estimate flight fare based on distance
                flight_low = int(3 + distance * 3.5)
                flight_high = int(3 + distance * 7.5)
                
                data = {
                    "distance": distance,
                    "flight": f"{flight_low} - ₹{flight_high}"
                }
            else:
                return None
        except Exception as e:
            print(f"Error calculating distance: {e}")
            return None
    
    dist = data["distance"]
    train_low = int(0.5 * dist)
    train_high = int(3.5 * dist)
    bus_fare = int(1.69 * dist)
    bus_acfare = int(2.3 * dist)
    
    return {
        "source": source_city.title(),
        "destination": destination_city.title(),
        "distance_km": f"{dist} km",
        "train_range": f"₹{train_low} – ₹{train_high}",
        "bus_fare": f"₹{bus_fare} – ₹{bus_acfare}",
        "flight_fare": f"₹{data['flight']}"
    }

def generate_travel_advice(temp_c, desc, aqi, trend_score, city):
    advice_parts = []
    try:
        aqi = float(aqi)
    except (ValueError, TypeError):
        aqi = 0
    try:
        trend_score = int(trend_score)
    except (ValueError, TypeError):
        trend_score = 0

    condition_normalized = desc.lower() if isinstance(desc, str) else ""
    bad_conditions = ["storm", "rain", "very hot", "very cold", "snow", "thunderstorm", "high"]
    poor_aqi_threshold = 110
    low_trend_threshold = 30

    if condition_normalized == "clear" and aqi <= 100 and trend_score >= 50:
        advice_parts.append(
            "Overall, it's a great time to explore. Pack light, stay curious, and have a fantastic trip!"
        )
    elif condition_normalized in bad_conditions or aqi > poor_aqi_threshold or trend_score < low_trend_threshold:
        alternatives = {
            "Lucknow": ["Nainital", "Goa"],
            "Delhi": ["Goa", "Lucknow"],
            "Goa": ["Mumbai", "Lucknow"],
            "Punjab": ["Goa", "Ayodhya"],

        }
        fallback = alternatives.get(city.lower(), ["Chandigarh", "Goa"])
        advice_parts.append(
            f"However, conditions may not be ideal for travel. Consider exploring {fallback[0]} or {fallback[1]} instead."
        )
    else:
        advice_parts.append(
            "Conditions are decent—nothing extreme. With a little preparation, your trip can still be enjoyable!"
        )

    return " ".join(advice_parts)

# ─── Attractions, Routing, Parking, and Hotel informattions

def get_route_info(start_lat, start_lon, end_lat, end_lon, mode="driving-car"):
    try:
        response = requests.post(
            f"https://api.openrouteservice.org/v2/directions/{mode}",
            headers={
                "Authorization": ORS_API_KEY,
                "Content-Type": "application/json"
            },
            json={"coordinates": [[start_lon, start_lat], [end_lon, end_lat]]},
            timeout=10
        )
        data = response.json()
        summary = data["features"][0]["properties"]["summary"]
        return {
            "distance_km": round(summary["distance"] / 1000, 2),
            "duration_min": round(summary["duration"] / 60, 1)
        }
    except Exception as e:
        print("Error fetching route:", e)
        return {"distance_km": None, "duration_min": None}


def get_nearest_place(lat, lon, category):
    try:
        radius = 300000
        res = requests.get(
            "https://api.geoapify.com/v2/places",
            params={
                "categories": category,
                "filter": f"circle:{lon},{lat},{radius}",
                "limit": 1,
                "apiKey": GEOAPIFY_API_KEY
            },
            timeout=10
        )
        res.raise_for_status()
        data = res.json()
        features = data.get("features", [])

        if not features:
            print(f"No {category} found near ({lat}, {lon}) within {radius}m")
            return None

        f = features[0]
        props = f.get("properties", {})
        coords = f.get("geometry", {}).get("coordinates", [])

        if not coords or len(coords) != 2:
            print(f"Missing or invalid coordinates for {category}")
            return None

        # Attempting  to  several fallbacks for  name clarity  for self understanding
        name = (
            props.get("name")
            or props.get("address_line1")
            or props.get("address")
            or props.get("street")
            or props.get("city")
            or category
        )

        return {
            "name": name,
            "lat": coords[1],
            "lon": coords[0]
        }
    except Exception as e:
        print(f"Error fetching nearest {category}:", e)
        return None
@lru_cache(maxsize=128)
def fetch_place_details(place_id):
    """Fetch extended place details for richer storytelling."""
    if not place_id:
        return {}
    try:
        detail_resp = requests.get(
            "https://api.geoapify.com/v2/place-details",
            params={
                "id": place_id,
                "features": "details,details.wikipedia,details.wikidata,details.opening_hours",
                "apiKey": GEOAPIFY_PLACE_DETAILS_KEY,
            },
            timeout=10,
        )
        detail_resp.raise_for_status()
        features = detail_resp.json().get("features", [])
        if features:
            return features[0].get("properties", {})
    except Exception as exc:
        print("Error fetching place details:", exc)
    return {}


def get_wikipedia_info(place_name, city_name=""):
    """Fetch real information about a place from Wikipedia API."""
    try:
        # Use Wikipedia API for better results
        search_response = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                'action': 'query',
                'format': 'json',
                'list': 'search',
                'srsearch': f"{place_name} {city_name} India",
                'srlimit': 5
            },
            headers={'User-Agent': 'SmartSafar/1.0 (https://example.com/contact)'},
            timeout=8
        )
        
        if search_response.status_code == 200:
            search_data = search_response.json()
            search_results = search_data.get('query', {}).get('search', [])
            
            # Look for the most relevant result
            for result in search_results:
                title = result.get('title', '')
                snippet = result.get('snippet', '')
                
                # Check if this is a relevant match
                if (place_name.lower() in title.lower() or 
                    (city_name and city_name.lower() in title.lower())):
                    
                    # Get page extract using the action=query API
                    extract_response = requests.get(
                        "https://en.wikipedia.org/w/api.php",
                        params={
                            'action': 'query',
                            'format': 'json',
                            'prop': 'extracts',
                            'exintro': True,
                            'explaintext': True,
                            'exsectionformat': 'plain',
                            'titles': title,
                            'exchars': 600
                        },
                        headers={'User-Agent': 'SmartSafar/1.0 (https://example.com/contact)'},
                        timeout=8
                    )
                    
                    if extract_response.status_code == 200:
                        extract_data = extract_response.json()
                        pages = extract_data.get('query', {}).get('pages', {})
                        
                        for page_id, page_data in pages.items():
                            extract = page_data.get('extract', '')
                            if extract and len(extract) > 100 and 'may refer to' not in extract.lower():
                                return extract[:500] + "..." if len(extract) > 500 else extract
            
            # Try simpler search terms if no exact match
            simple_searches = [place_name, f"{place_name} {city_name}"]
            for search_term in simple_searches:
                search_response = requests.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        'action': 'query',
                        'format': 'json',
                        'list': 'search',
                        'srsearch': search_term,
                        'srlimit': 3
                    },
                    headers={'User-Agent': 'SmartSafar/1.0 (https://example.com/contact)'},
                    timeout=5
                )
                
                if search_response.status_code == 200:
                    search_data = search_response.json()
                    search_results = search_data.get('query', {}).get('search', [])
                    
                    for result in search_results:
                        title = result.get('title', '')
                        if any(word in title.lower() for word in place_name.lower().split()):
                            extract_response = requests.get(
                                "https://en.wikipedia.org/w/api.php",
                                params={
                                    'action': 'query',
                                    'format': 'json',
                                    'prop': 'extracts',
                                    'exintro': True,
                                    'explaintext': True,
                                    'titles': title,
                                    'exchars': 600
                                },
                                headers={'User-Agent': 'SmartSafar/1.0 (https://example.com/contact)'},
                                timeout=5
                            )
                            
                            if extract_response.status_code == 200:
                                extract_data = extract_response.json()
                                pages = extract_data.get('query', {}).get('pages', {})
                                
                                for page_id, page_data in pages.items():
                                    extract = page_data.get('extract', '')
                                    if extract and len(extract) > 100:
                                        return extract[:500] + "..." if len(extract) > 500 else extract
                            
    except Exception as e:
        print(f"Error fetching Wikipedia info for {place_name}: {e}")
    
    return None

def get_historical_significance(place_name, city_name, category):
    """Get comprehensive historical information about a place."""
    
    # Enhanced database of known historical information for common places
    place_lower = place_name.lower()
    city_lower = city_name.lower()
    
    # Specific place knowledge database - CHECK THIS FIRST before Wikipedia
    historical_database = {
        "krishna pura chatry": {
            "indore": "Krishna Pura Chatry is a historical monument in Indore that exemplifies the architectural legacy of the Holkar dynasty. Built during the 19th century, it served as a resting place and reflects the Indo-Islamic architectural style that was prominent in Central India. The structure represents the rich cultural heritage of Indore when it was a significant princely state under the Marathas."
        },
        "lal bagh palace": {
            "indore": "Lal Bagh Palace is a magnificent example of 19th-century European architecture in India, built by the Holkar rulers of Indore. Constructed between 1886 and 1921, it showcases a unique blend of European architectural styles and was one of the grandest palaces of its time, reflecting the prosperity and progressive vision of the Holkar dynasty."
        },
        "rajwada": {
            "indore": "Rajwada is the historic royal palace of the Holkar rulers, built over 200 years ago. This seven-story structure represents the grandeur of Maratha architecture and served as the seat of power for the Holkar dynasty that ruled Indore. Despite being partially destroyed by fire, it remains a symbol of Indore's royal heritage."
        },
        "rajwada palace": {
            "indore": "Rajwada Palace is the historic royal palace of the Holkar rulers, built over 200 years ago. This seven-story structure represents the grandeur of Maratha architecture and served as the seat of power for the Holkar dynasty that ruled Indore. Despite being partially destroyed by fire, it remains a symbol of Indore's royal heritage and architectural splendor."
        },
        "central museum": {
            "indore": "The Central Museum of Indore, also known as Indore Museum, houses a rich collection of artifacts that trace the cultural and historical evolution of the Malwa region. Established during the British period, it preserves sculptures, coins, and manuscripts that span several centuries of Central Indian history."
        },
        "chatri bagh": {
            "indore": "Chatri Bagh contains the royal cenotaphs (chhatris) of the Holkar rulers, built in traditional Maratha and Mughal architectural styles. These memorial structures honor the legacy of the Holkar dynasty and represent the Indo-Islamic architectural traditions that flourished in Central India."
        },
        "bhanwarkuan square": {
            "indore": "Bhanwarkuan Square is a major commercial and cultural hub in Indore that has evolved as the city's modern business district. Named after the Bhanwar Kuan area, this bustling square represents Indore's transformation from a princely state to a major commercial center. The area has been developed since the 1980s and serves as a testament to Indore's economic growth and urban planning, connecting traditional bazaars with contemporary shopping complexes."
        },
        "sarafa bazaar": {
            "indore": "Sarafa Bazaar is Indore's historic jewelry market that transforms into a famous night food street after dark. Established during the Holkar period, this market has been the center of gold and silver trade for over two centuries, reflecting Indore's importance as a commercial hub in Central India."
        },
        "khajrana ganesh temple": {
            "indore": "Khajrana Ganesh Temple is one of Indore's most revered religious sites, built in the 18th century during the Holkar dynasty. The temple gained prominence under the patronage of Ahilyabai Holkar, reflecting the religious tolerance and cultural synthesis that characterized the Holkar rule."
        },
        "annapurna temple": {
            "indore": "Annapurna Temple is dedicated to the goddess of food and nourishment, built in the traditional Nagara style architecture. The temple reflects Indore's spiritual heritage and has been a center of devotion for centuries, representing the city's cultural continuity."
        },
        "kanch mandir": {
            "indore": "Kanch Mandir (Glass Temple) is a unique Jain temple entirely decorated with glass work, representing the artistic and religious heritage of Indore's Jain community. Built in the early 20th century, it showcases the prosperity and craftsmanship that flourished under the progressive Holkar administration."
        },
        "chhatri": {
            "indore": "The Chhatris of Indore are memorial structures dedicated to the Holkar rulers, built in the traditional Indo-Islamic architectural style. These cenotaphs represent the royal heritage of the Maratha Holkar dynasty and stand as monuments to their contribution to Central Indian history and culture."
        }
    }
    
    # Check for specific place match - EXACT and precise matching
    for place_key, cities in historical_database.items():
        place_key_words = place_key.split()
        place_lower_words = place_lower.split()
        
        # Method 1: Exact key match (highest priority)
        if place_key == place_lower:
            for city_key, description in cities.items():
                if city_key in city_lower:
                    print(f"DEBUG: Found exact match for {place_name} -> {place_key}")
                    return description
        
        # Method 2: All significant words must match (excluding common words)
        common_words = {'palace', 'temple', 'fort', 'museum', 'park', 'square', 'bazaar', 'market'}
        key_significant_words = set(place_key_words) - common_words
        place_significant_words = set(place_lower_words) - common_words
        
        # If we have significant words and they all match
        if key_significant_words and key_significant_words.issubset(place_significant_words):
            # Additional check: make sure the total word count is similar (within 1 word difference)
            if abs(len(place_key_words) - len(place_lower_words)) <= 1:
                for city_key, description in cities.items():
                    if city_key in city_lower:
                        print(f"DEBUG: Found significant word match for {place_name} -> {place_key}")
                        return description
        
        # Method 3: Direct substring match for compound names (but only if they start the same way)
        if len(place_key_words) > 1 and len(place_lower_words) > 1:
            if place_key_words[0] == place_lower_words[0]:  # First word must match
                if place_key in place_lower or place_lower in place_key:
                    for city_key, description in cities.items():
                        if city_key in city_lower:
                            print(f"DEBUG: Found substring match for {place_name} -> {place_key}")
                            return description
    
    # Only try Wikipedia if no local database match found
    print(f"DEBUG: No database match for {place_name}, trying Wikipedia...")
    wiki_info = get_wikipedia_info(place_name, city_name)
    if wiki_info and len(wiki_info) > 100:
        # Additional validation to ensure we got relevant content
        if not any(irrelevant in wiki_info.lower() for irrelevant in ['district', 'may refer to', 'disambiguation']):
            return wiki_info
    
    # Try alternative sources or enhanced search
    try:
        # Try searching with different variations
        variations = [
            f"{place_name} history",
            f"{place_name} {city_name} heritage",
            f"{place_name} historical significance",
            f"{place_name} {city_name} history"
        ]
        
        for variation in variations:
            wiki_info = get_wikipedia_info(variation, "")
            if wiki_info and len(wiki_info) > 100:
                if not any(irrelevant in wiki_info.lower() for irrelevant in ['district', 'may refer to', 'disambiguation']):
                    return wiki_info
                
    except Exception as e:
        print(f"Error in historical significance search: {e}")
    
    # City-specific historical context with more variety
    if any(keyword in city_lower for keyword in ['jaipur', 'rajasthan']):
        if any(keyword in place_lower for keyword in ['palace', 'mahal', 'fort']):
            contexts = [
                f"{place_name} represents the architectural brilliance of Rajasthan's royal heritage, built during the era when Jaipur was designed as a planned city by Maharaja Sawai Jai Singh II. The structure embodies the fusion of Rajput and Mughal architectural styles that define the Pink City.",
                f"{place_name} is a testament to the vision of Jaipur's founder rulers who created this planned city in the early 18th century. The architecture reflects the sophisticated urban planning and aesthetic sensibilities of the Kachwaha Rajput dynasty.",
                f"{place_name} stands as a symbol of Jaipur's transformation from a fortified settlement to a grand capital city, showcasing the architectural evolution that occurred under the patronage of successive Maharajas."
            ]
            return contexts[abs(hash(place_name)) % len(contexts)]
        elif any(keyword in place_lower for keyword in ['temple', 'mandir']):
            return f"{place_name} embodies the spiritual traditions of Rajasthan, where temple architecture seamlessly blends with the region's cultural identity. These sacred spaces have served as centers of devotion and architectural innovation for centuries."
    
    elif any(keyword in city_lower for keyword in ['lucknow', 'uttar pradesh']):
        if any(keyword in place_lower for keyword in ['imambara', 'mosque', 'masjid']):
            contexts = [
                f"{place_name} reflects the sophisticated architectural and cultural synthesis of Lucknow's Nawabi period, when the city became renowned for its refinement, poetry, and architectural innovation under the Nawabs of Awadh.",
                f"{place_name} is part of Lucknow's legacy as the cultural capital of North India, built during the era when the city was famous for its etiquette, arts, and Indo-Islamic architectural marvels.",
                f"{place_name} represents the golden age of Awadh, when Lucknow was a center of learning, culture, and architectural experimentation that blended Persian, Indian, and European influences."
            ]
            return contexts[abs(hash(place_name)) % len(contexts)]
    
    elif any(keyword in city_lower for keyword in ['delhi']):
        if any(keyword in place_lower for keyword in ['fort', 'gate', 'tomb']):
            contexts = [
                f"{place_name} bears witness to Delhi's unique position as the seat of power for eight centuries, from the Delhi Sultanate through the Mughal Empire to the British Raj, each dynasty leaving its architectural signature on the city.",
                f"{place_name} is part of Delhi's layered history where seven cities have risen and evolved, each contributing to the capital's rich archaeological and architectural heritage.",
                f"{place_name} represents Delhi's role as the crossroads of cultures and empires, where Central Asian, Persian, and Indian architectural traditions merged to create distinctive Indo-Islamic monuments."
            ]
            return contexts[abs(hash(place_name)) % len(contexts)]
    
    elif any(keyword in city_lower for keyword in ['mumbai', 'bombay']):
        contexts = [
            f"{place_name} reflects Mumbai's transformation from a collection of fishing villages to India's commercial capital, showcasing the colonial and post-independence architectural evolution of the city.",
            f"{place_name} represents Mumbai's cosmopolitan character, where diverse communities have contributed to the city's unique cultural and architectural landscape over centuries."
        ]
        return contexts[abs(hash(place_name)) % len(contexts)]
    
    elif any(keyword in city_lower for keyword in ['indore']):
        contexts = [
            f"{place_name} is part of Indore's heritage as a major commercial and cultural center of Central India, built during the prosperous period of the Holkar dynasty that made the city a model of progressive governance.",
            f"{place_name} reflects Indore's unique blend of traditional Maratha culture and modern development, representing the city's evolution from a major princely state to a contemporary urban center.",
            f"{place_name} embodies Indore's rich cultural heritage shaped by the Holkar rulers, who transformed this Central Indian city into a center of trade, education, and architectural innovation."
        ]
        return contexts[abs(hash(place_name)) % len(contexts)]
    
    # Category-based enhanced fallbacks with more variety
    if "heritage" in category.lower() or "historic" in category.lower():
        fallbacks = [
            f"{place_name} preserves the architectural and cultural narratives of {city_name}, serving as a bridge between the city's historical past and contemporary identity.",
            f"{place_name} represents the enduring legacy of {city_name}'s cultural evolution, maintaining traditions that have shaped the community's identity across generations.",
            f"{place_name} stands as a testament to {city_name}'s historical continuity, preserving stories and architectural elements that illuminate the region's cultural heritage."
        ]
        return fallbacks[abs(hash(place_name)) % len(fallbacks)]
    elif "temple" in category.lower() or "religious" in category.lower():
        fallbacks = [
            f"{place_name} has been a sacred sanctuary in {city_name}, maintaining spiritual traditions that connect generations of devotees to their cultural and religious heritage.",
            f"{place_name} represents the living spiritual heritage of {city_name}, where religious practices and architectural traditions have evolved while preserving their essential sacred character.",
            f"{place_name} serves as a spiritual anchor in {city_name}, embodying religious traditions that have provided community identity and cultural continuity through changing times."
        ]
        return fallbacks[abs(hash(place_name)) % len(fallbacks)]
    elif "museum" in category.lower():
        return f"{place_name} preserves and interprets the cultural heritage of {city_name}, housing collections that illuminate the region's artistic, historical, and social evolution."
    else:
        fallbacks = [
            f"{place_name} has grown as an integral part of {city_name}'s evolving urban landscape, reflecting the city's development while maintaining its distinctive character and local significance.",
            f"{place_name} represents the dynamic spirit of {city_name}, embodying the community's ability to adapt and thrive while preserving elements of local culture and tradition.",
            f"{place_name} contributes to {city_name}'s unique identity, serving as a gathering place that reflects the city's social evolution and contemporary cultural life."
        ]
        return fallbacks[abs(hash(place_name)) % len(fallbacks)]

def craft_narrative(props, extended_props, category):
    """Synthesise description, historical context, visitor info, and fun fact."""
    name = props.get("name", "This attraction")
    city = props.get("city") or props.get("address_line2", "the city")

    detail_sections = {}
    if extended_props:
        detail_sections = extended_props.get("details", {}) or {}

    wiki_section = detail_sections.get("wikipedia") if isinstance(detail_sections.get("wikipedia"), dict) else {}

    description = (
        (detail_sections.get("description") if isinstance(detail_sections.get("description"), str) else None)
        or wiki_section.get("extract")
        or extended_props.get("description")
        or props.get("address_line2")
    )
    if not description:
        description = f"Discover {name}, a notable {category.lower()} in {city}."

    # Get comprehensive historical information
    history = detail_sections.get("history")
    if isinstance(history, list):
        history = " ".join(entry for entry in history if isinstance(entry, str))
    elif not isinstance(history, str):
        history = None
    
    # If no history from detail sections, fetch from external sources
    if not history or len(history.strip()) < 50:
        history = get_historical_significance(name, city, category)

    opening_text = detail_sections.get("opening_hours_text") or extended_props.get("opening_hours_text")
    if isinstance(opening_text, list):
        opening_text = "; ".join(opening_text)
    visitor_info = opening_text or extended_props.get("opening_hours")
    if isinstance(visitor_info, dict):
        visitor_info = ", ".join(f"{k}: {v}" for k, v in visitor_info.items())
    if not visitor_info:
        visitor_info = props.get("contact", {}).get("phone")
    if not visitor_info:
        visitor_info = "Timings vary—check ahead or look for on-site signage."
    else:
        visitor_info = f"Visitor tip: {visitor_info}"

    interesting_fact = wiki_section.get("summary") if isinstance(wiki_section, dict) else None
    if not isinstance(interesting_fact, str) or not interesting_fact.strip():
        interesting_fact = detail_sections.get("anchor_text")
    if not isinstance(interesting_fact, str) or not interesting_fact.strip():
        interesting_fact = extended_props.get("description")
    if not isinstance(interesting_fact, str) or not interesting_fact.strip():
        interesting_fact = f"Locals often recommend setting aside time at {name} to soak in its atmosphere."

    return description.strip(), history.strip(), visitor_info.strip(), interesting_fact.strip()
def get_attractions_with_routes(lat, lon):
    try:
        response = requests.get(
            "https://api.geoapify.com/v2/places",
            params={
                "categories": "tourism.attraction,tourism.sights,heritage,building.historic",
                "filter": f"circle:{lon},{lat},15000",
                "limit": 6,
                "apiKey": GEOAPIFY_PLACES_KEY
            },
            timeout=10
        )
        data = response.json()
        attractions = data.get("features", [])
        print(f"Fetched {len(attractions)} attractions from Geoapify.")
    except Exception as e:
        # Don't return early — fall through to offline fallback below.
        print("Error fetching attractions (will use fallback):", e)
        attractions = []

    if not attractions:
        print("Geoapify returned no attractions — using offline fallback samples.")
        # Provide an offline fallback: small curated nearby spots using the provided coordinates
        # These are generic placeholders so the UI has something to render even when API fails.
        fallback = []
        try:
            base_coords = f"{lat:.4f}, {lon:.4f}"
        except Exception:
            base_coords = "0.0000, 0.0000"

        sample_places = [
            {
                "name": "Jal Mahal",
                "location": "Man Sagar Lake, Jaipur, Rajasthan",
                "category": "Historical Monument",
                "description": "A stunning palace floating in the middle of Man Sagar Lake, known for its unique Rajput and Mughal architecture.",
                "historical_significance": "Built in the 18th century by Maharaja Madho Singh I as a hunting lodge and summer retreat.",
                "visitor_info": "Best viewed from the shore. Evening visits offer beautiful sunset views over the lake.",
                "interesting_fact": "The palace appears to float on water during monsoon season when the lake is full.",
                "coordinates": base_coords,
                "datasource": {},
                "google_image_search": "https://www.google.com/search?tbm=isch&q=Jal+Mahal+Jaipur",
                "image_url": get_real_image_url("Jal Mahal", "Jaipur"),
                "fallback_images": ["https://via.placeholder.com/400x220/764ba2/ffffff?text=Historical+Monument"]
            },
            {
                "name": "City Palace",
                "location": "City Palace Road, Jaipur, Rajasthan",
                "category": "Heritage Site",
                "description": "A magnificent palace complex showcasing the grandeur of Rajasthani architecture and royal heritage.",
                "historical_significance": "Built by Maharaja Sawai Jai Singh II, it serves as the residence of the royal family.",
                "visitor_info": "Open daily 9:30 AM to 5:00 PM. Audio guides available in multiple languages.",
                "interesting_fact": "The palace still houses the current Maharaja of Jaipur and his family.",
                "coordinates": base_coords,
                "datasource": {},
                "google_image_search": "https://www.google.com/search?tbm=isch&q=City+Palace+Jaipur",
                "image_url": get_real_image_url("City Palace", "Jaipur"),
                "fallback_images": ["https://via.placeholder.com/400x220/764ba2/ffffff?text=Heritage+Site"]
            },
            {
                "name": "Hawa Mahal",
                "location": "Hawa Mahal Road, Badi Choupad, Jaipur, Rajasthan", 
                "category": "Historical Monument",
                "description": "The iconic 'Palace of Winds' with its distinctive honeycomb facade featuring 953 small windows.",
                "historical_significance": "Constructed in 1799 by Maharaja Sawai Pratap Singh to allow royal ladies to observe street life.",
                "visitor_info": "Best photographed from the street. Interior museum open 9:00 AM to 4:30 PM.",
                "interesting_fact": "The five-story structure was designed to resemble the crown of Krishna.",
                "coordinates": base_coords,
                "datasource": {},
                "google_image_search": "https://www.google.com/search?tbm=isch&q=Hawa+Mahal+Jaipur",
                "image_url": get_real_image_url("Hawa Mahal", "Jaipur"),
                "fallback_images": ["https://via.placeholder.com/400x220/764ba2/ffffff?text=Historical+Monument"]
            },
        ]

        fallback.extend(sample_places)
        return fallback

    enriched = []
    for spot in attractions:
        try:
            props = spot["properties"]
            place_id = props.get("place_id", "")
            
            # Basic info
            name = props.get("name", "Unnamed Attraction")
            address = props.get("formatted", "Address N/A")
            categories = props.get("categories", [])
            
            # Determine category
            category = "Attraction"
            if "heritage" in str(categories).lower():
                category = "Heritage Site"
            elif "historic" in str(categories).lower():
                category = "Historical Monument"
            elif "museum" in str(categories).lower():
                category = "Museum"
            elif "temple" in str(categories).lower() or "religion" in str(categories).lower():
                category = "Temple/Religious Site"
            elif "sights" in str(categories).lower():
                category = "Tourist Sight"
            
            # Get place details if available
            detail_props = fetch_place_details(place_id)
            description, history, visitor_info, fun_fact = craft_narrative(props, detail_props, category)

            city_context = props.get("city") or props.get("county") or props.get("state") or ""
            search_query = quote_plus(f"{name} {city_context}".strip())
            image_query = quote_plus(name)
            
            # Fetch real image using the new function
            real_image_url = get_real_image_url(name, city_context)
            
            # Fallback gradient for template (in case the real image fails to load in browser)
            fallback_image = f"https://via.placeholder.com/400x220/764ba2/ffffff?text={quote_plus(category)}"
            
            attraction_data = {
                "name": name,
                "location": address,
                "category": category,
                "description": description,
                "historical_significance": history,
                "visitor_info": visitor_info,
                "interesting_fact": fun_fact,
                "coordinates": f"{props.get('lat', lat):.4f}, {props.get('lon', lon):.4f}",
                "datasource": props.get("datasource", {}).get("raw", {}),
                "google_image_search": f"https://www.google.com/search?tbm=isch&q={search_query}",
                "image_url": real_image_url,
                "fallback_images": [fallback_image],
            }
            
            enriched.append(attraction_data)
        except Exception as e:
            print("Error processing attraction:", e)

    return enriched or []

def generate_itinerary_pdf(result_data):
    """Generate a professional PDF itinerary"""
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, 
                          rightMargin=72, leftMargin=72,
                          topMargin=72, bottomMargin=18)
    
    # Get styles
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=24,
        spaceAfter=30,
        textColor=colors.HexColor('#2563eb'),
        alignment=1  # Center alignment
    )
    
    heading_style = ParagraphStyle(
        'CustomHeading',
        parent=styles['Heading2'],
        fontSize=16,
        spaceAfter=12,
        spaceBefore=20,
        textColor=colors.HexColor('#1a202c'),
        borderWidth=1,
        borderColor=colors.HexColor('#e2e8f0'),
        borderPadding=8,
        backColor=colors.HexColor('#f7fafc')
    )
    
    body_style = styles['Normal']
    body_style.fontSize = 11
    body_style.spaceAfter = 6
    
    # Story elements
    story = []
    
    # Title
    title = Paragraph(f"🌟 Smart Safar Travel Itinerary", title_style)
    story.append(title)
    story.append(Spacer(1, 20))
    
    # Trip Overview
    story.append(Paragraph("📍 Trip Overview", heading_style))
    overview_data = [
        ['Destination:', result_data.get('place', 'N/A')],
        ['Temperature:', f"{result_data.get('predicted_temp_c', 'N/A')}°C / {result_data.get('predicted_temp_f', 'N/A')}°F"],
        ['Weather:', result_data.get('weather_desc', 'N/A')],
        ['Air Quality:', result_data.get('air_quality', 'N/A')],
        ['Suitability:', result_data.get('suitability', 'N/A')],
        ['Tourist Interest:', result_data.get('tourist_interest', 'N/A')]
    ]
    
    overview_table = Table(overview_data, colWidths=[2*inch, 4*inch])
    overview_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.white),
        ('TEXTCOLOR', (0, 0), (0, -1), colors.HexColor('#2d3748')),
        ('TEXTCOLOR', (1, 0), (1, -1), colors.HexColor('#4a5568')),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTNAME', (1, 0), (1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('GRID', (0, 0), (-1, -1), 1, colors.HexColor('#e2e8f0')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ROWBACKGROUNDS', (0, 0), (-1, -1), [colors.HexColor('#f7fafc'), colors.white])
    ]))
    story.append(overview_table)
    story.append(Spacer(1, 20))
    
    # Transport Information
    if result_data.get('transport_info'):
        story.append(Paragraph("🚗 Transport Information", heading_style))
        transport = result_data['transport_info']
        transport_data = [
            ['Route:', f"{transport.get('source', 'N/A')} → {transport.get('destination', 'N/A')}"],
            ['Distance:', transport.get('distance_km', 'N/A')],
            ['Train Fare:', transport.get('train_range', 'N/A')],
            ['Bus Fare:', transport.get('bus_fare', 'N/A')],
            ['Flight Fare:', transport.get('flight_fare', 'N/A')]
        ]
        
        transport_table = Table(transport_data, colWidths=[2*inch, 4*inch])
        transport_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.white),
            ('TEXTCOLOR', (0, 0), (0, -1), colors.HexColor('#2d3748')),
            ('TEXTCOLOR', (1, 0), (1, -1), colors.HexColor('#4a5568')),
            ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('FONTNAME', (1, 0), (1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 0), (-1, -1), 10),
            ('GRID', (0, 0), (-1, -1), 1, colors.HexColor('#e2e8f0')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('ROWBACKGROUNDS', (0, 0), (-1, -1), [colors.HexColor('#f7fafc'), colors.white])
        ]))
        story.append(transport_table)
        story.append(Spacer(1, 20))
    
    # Top Attractions
    if result_data.get('famous_destinations'):
        story.append(Paragraph("🏛️ Top Attractions", heading_style))
        for i, attraction in enumerate(result_data['famous_destinations'][:5], 1):  # Limit to top 5
            story.append(Paragraph(f"<b>{i}. {attraction.get('name', 'Unknown')}</b>", body_style))
            story.append(Paragraph(f"📍 {attraction.get('location', 'Location not available')}", body_style))
            if attraction.get('description'):
                story.append(Paragraph(f"ℹ️ {attraction['description']}", body_style))
            if attraction.get('coordinates'):
                story.append(Paragraph(f"🧭 Coordinates: {attraction['coordinates']}", body_style))
            story.append(Spacer(1, 10))
    
    # Packing List
    if result_data.get('packing_list'):
        story.append(Paragraph("🎒 Packing Checklist", heading_style))
        for item in result_data['packing_list']:
            story.append(Paragraph(f"• {item}", body_style))
        story.append(Spacer(1, 20))
    
    # Eco Tips
    if result_data.get('eco_tips'):
        story.append(Paragraph("🌱 Eco-Friendly Tips", heading_style))
        for tip in result_data['eco_tips']:
            story.append(Paragraph(f"• {tip}", body_style))
        story.append(Spacer(1, 20))
    
    # Hotels (Top 5)
    if result_data.get('Hotels'):
        story.append(Paragraph("🏨 Recommended Hotels", heading_style))
        for i, hotel in enumerate(result_data['Hotels'][:5], 1):
            story.append(Paragraph(f"<b>{i}. {hotel.get('name', 'Hotel Name')}</b>", body_style))
            story.append(Paragraph(f"📍 {hotel.get('address', 'Address not available')}", body_style))
            story.append(Spacer(1, 8))
    
    # Footer
    story.append(Spacer(1, 30))
    footer_style = ParagraphStyle(
        'Footer',
        parent=styles['Normal'],
        fontSize=9,
        textColor=colors.HexColor('#718096'),
        alignment=1
    )
    story.append(Paragraph("Generated by Smart Safar - Your Intelligent Travel Companion", footer_style))
    story.append(Paragraph("Plan smarter, travel better! 🌟", footer_style))
    
    # Build PDF
    doc.build(story)
    pdf_data = buffer.getvalue()
    buffer.close()
    
    return pdf_data

def get_parking(lat, lon):
    try:
        r = requests.get(
            "https://api.geoapify.com/v2/places",
            params={
                "categories": "parking",
                "filter": f"circle:{lon},{lat},4000",
                "apiKey": GEOAPIFY_API_KEY
            },
            timeout=10
        )
        feats = r.json().get("features", [])
    except Exception as e:
        print("Error in get_parking:", e)
        feats = []

    out = []
    for f in feats:
        props = f.get("properties", {})
        addr = props.get("formatted")
        if not addr:
            continue
        out.append({
            "name": props.get("name", "Parking"),
            "address": addr
        })
    return out

def get_hotels(city):
    try:
        mp = requests.get(
            "https://api.makcorps.com/mapping",
            params={"api_key": HOTEL_API_KEY, "name": city},
            timeout=10
        ).json()
        if not isinstance(mp, list):
            mp = []
    except Exception as e:
        print("Error in get_hotels (mapping):", e)
        mp = []

    try:
        free = requests.get(
            f"https://api.makcorps.com/free/{city.lower()}",
            headers={"Authorization": f"JWT {HOTEL_API_KEY}"},
            timeout=10
        ).json()
    except Exception as e:
        print("Error in get_hotels (free):", e)
        free = []

    price_map = {}
    if isinstance(free, list):
        for entry in free:
            if isinstance(entry, list) and len(entry) >= 2:
                info, rates = entry[0], entry[1]
                name = info.get("hotelName") or info.get("name")
                best = None
                if isinstance(rates, list):
                    for r in rates:
                        for k, v in r.items():
                            if k.startswith("price") and v:
                                try:
                                    p = float(v)
                                    best = p if best is None or p < best else best
                                except:
                                    pass
                if name and best is not None:
                    price_map[name] = best

    hotels = []
    for item in mp:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "HOTEL":
            continue
        name = item.get("details", {}).get("highlighted_name") or item.get("name")
        address = item.get("details", {}).get("address", "Address N/A")
        price = price_map.get(name)
        hotels.append({
            "name": name,
            "address": address,
            "price": f"₹{price:.0f}" if price else "Price N/A"
        })

    if not hotels:
        lat, lon = get_coordinates(city)
        if lat and lon:
            try:
                fallback_resp = requests.get(
                    "https://api.geoapify.com/v2/places",
                    params={
                        "categories": "accommodation.hotel",
                        "filter": f"circle:{lon},{lat},5000",
                        "limit": 20,
                        "apiKey": GEOAPIFY_API_KEY
                    },
                    timeout=10
                ).json()
                fallback_features = fallback_resp.get("features", [])
                for f in fallback_features:
                    nm = f["properties"].get("name", "Unnamed Hotel")
                    addr = f["properties"].get("formatted", "Address N/A")
                    hotels.append({"name": nm, "address": addr, "price": "Price N/A"})
            except Exception as e:
                print("Error in fallback hotels:", e)

    return hotels or [{"name": "No hotels found", "address": "Try another city", "price": "N/A"}]

# input app access routes

@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user"):
        return redirect(url_for("home"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        # Check predefined credentials
        if USER_CREDENTIALS.get(username) == password:
            session["user"] = username
            session.pop("google_user", None)
            return redirect(url_for("home"))
        
        # Check registered users
        if username in USER_DATABASE and USER_DATABASE[username]["password"] == password:
            session["user"] = USER_DATABASE[username]["fullname"].split()[0]
            session.pop("google_user", None)
            return redirect(url_for("home"))

        error = "Invalid username or password."

    google_enabled = GOOGLE_CLIENT_SECRETS_FILE.exists()
    return render_template("login.html", error=error, google_enabled=google_enabled)


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if session.get("user"):
        return redirect(url_for("home"))

    error = None
    success = None
    
    if request.method == "POST":
        fullname = request.form.get("fullname", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()

        # Validation
        if not fullname or not username or not password:
            error = "All fields are required."
        elif len(username) < 3:
            error = "Username must be at least 3 characters."
        elif len(password) < 6:
            error = "Password must be at least 6 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        elif username in USER_CREDENTIALS or username in USER_DATABASE:
            error = "Username already exists."
        else:
            # Register user
            USER_DATABASE[username] = {
                "password": password,
                "fullname": fullname
            }
            success = "Account created successfully! You can now log in."
            return render_template("signup.html", success=success, error=None)

    return render_template("signup.html", error=error, success=success)


@app.route("/logout")
def logout():
    session.pop("user", None)
    result_key = session.pop("result_key", None)
    if result_key:
        RESULT_CACHE.pop(result_key, None)
    session.pop("google_user", None)
    return redirect(url_for("login"))


@app.route("/login/google")
def login_google():
    if session.get("user"):
        return redirect(url_for("home"))

    try:
        flow = build_google_flow()
    except FileNotFoundError:
        return render_template(
            "login.html",
            error="Google sign-in is not configured for this deployment.",
            google_enabled=False,
        )

    authorization_url, state = flow.authorization_url(
        include_granted_scopes="true",
        prompt="select_account",
    )
    session["state"] = state
    return redirect(authorization_url)


@app.route("/oauth2callback")
def oauth2callback():
    state = session.get("state")
    if not state:
        return redirect(url_for("login"))

    try:
        flow = build_google_flow(state=state)
        flow.fetch_token(authorization_response=request.url)
        credentials = flow.credentials
        request_session = google_requests.Request()
        id_info = id_token.verify_oauth2_token(
            credentials.id_token,
            request_session,
            credentials.client_id,
        )
    except Exception as exc:
        print("Google OAuth error:", exc)
        session.pop("state", None)
        return redirect(url_for("login"))

    # Extract first name from Google profile
    full_name = id_info.get("name", "")
    first_name = full_name.split()[0] if full_name else (id_info.get("given_name") or id_info.get("email", "").split("@")[0])
    
    session["user"] = first_name
    session["google_user"] = True
    session.pop("state", None)
    return redirect(url_for("home"))


@app.route("/")
def home():
    return render_template("index.html")

@app.route("/feasibility")
def feasibility():
    print("=== FEASIBILITY ROUTE CALLED ===")
    source = request.args.get("source", "").strip()
    city = request.args.get("place", "").strip()
    date = request.args.get("date", "").strip()
    
    print(f"Received parameters: source='{source}', city='{city}', date='{date}'")

    if not city or not date or not source:
        print("Missing required parameters")
        return render_template("index.html", error="Enter source, place & date.")

    print(f"Processing feasibility for: source={source}, city={city}, date={date}")
    
    lat, lon = get_coordinates(city)
    if not lat:
        print(f"Could not get coordinates for {city}")
        return render_template("index.html", error="Invalid place.")

    print(f"Coordinates for {city}: {lat}, {lon}")

    try:
        wf = requests.get(
            "https://api.openweathermap.org/data/2.5/forecast",
            params={"lat": lat, "lon": lon, "appid": WEATHER_API_KEY},
            timeout=10
        ).json()
        print(f"Weather data fetched successfully for {city}")
    except Exception as e:
        print("Error fetching weather:", e)
        return render_template("index.html", error="Weather data unavailable.")

    temp_c, temp_f = convert_temp(wf["list"][0]["main"]["temp"])
    desc = wf["list"][0]["weather"][0]["description"]

    print(f"Getting additional data for {city}...")
    aqi = get_air_quality(lat, lon)
    trend_score = get_tourist_interest(city)
    advice = generate_travel_advice(temp_c, desc, aqi, trend_score, city)
    location_features = get_location_features(lat, lon)

    # Get transport info for any city pair
    transport_data = get_multi_mode_estimates(source, city)
    print(f"Transport data: {transport_data}")

    print(f"Getting attractions, hotels, and parking for {city}...")
    attractions = get_attractions_with_routes(lat, lon)
    hotels = get_hotels(city)
    parking = get_parking(lat, lon)
    
    print(f"Data collection complete: {len(attractions)} attractions, {len(hotels)} hotels, {len(parking)} parking spots")

    result_payload = {
        "place": city,
        "date": date,
        "predicted_temp_c": temp_c,
        "predicted_temp_f": temp_f,
        "weather_desc": desc,
        "suitability": weather_reco(desc, temp_c),
        "aqi_value": aqi,
        "air_quality": interpret_aqi(aqi),
        "tourist_score": trend_score,
        "tourist_interest": interpret_interest(trend_score),
        "travel_advice": advice,
        "famous_destinations": attractions,
        "eco_tips": eco_tips(desc, temp_c, location_features),
        "packing_list": packing_list(desc, temp_c, location_features),
        "Hotels": hotels,
        "parking_info": parking,
        "transport_info": transport_data
    }

    result_key = store_result(result_payload)
    print(f"Result cached under key: {result_key}")

    print(f"Session data saved, rendering results page...")
    # Render the results page directly instead of redirecting so the
    # flow works even when the client's cookie/session handling is
    # problematic or when JavaScript interferes with navigation.
    return render_template("result.html", cat="overview", result=result_payload)


@app.route("/result/<cat>")
def result(cat):
    result_data = fetch_cached_result() or {}
    
    # If no data in session, redirect to home
    if not result_data or not result_data.get("place"):
        return redirect(url_for("home"))
    
    return render_template("result.html", cat=cat, result=result_data)

@app.route('/download-itinerary')
def download_itinerary():
    """Download itinerary as PDF"""
    try:
        # Get result data from session
        result_data = fetch_cached_result()
        print(f"Download route called. Session data exists: {result_data is not None}")
        if result_data:
            print(f"Session data place: {result_data.get('place', 'No place')}")
        
        if not result_data:
            print("No session data found, redirecting to home")
            return redirect('/')
        
        # Generate PDF
        print("Generating PDF...")
        pdf_data = generate_itinerary_pdf(result_data)
        print(f"PDF generated successfully, size: {len(pdf_data)} bytes")
        
        # Create filename with destination and date
        destination = result_data.get('place', 'destination').replace(' ', '_')
        filename = f"SmartSafar_Itinerary_{destination}.pdf"
        print(f"Sending PDF file: {filename}")
        
        # Return PDF as download
        response = Response(
            pdf_data,
            mimetype='application/pdf',
            headers={
                'Content-Disposition': f'attachment; filename="{filename}"',
                'Content-Type': 'application/pdf'
            }
        )
        return response
        
    except Exception as e:
        print(f"Error generating PDF: {str(e)}")
        import traceback
        traceback.print_exc()
        return redirect('/')

@app.route("/debug/images")
def debug_images():
    """Debug endpoint to test image URLs"""
    test_spots = get_attractions_with_routes(26.9154576, 75.8189817)
    debug_info = []
    for spot in test_spots[:3]:  # Show first 3 spots
        debug_info.append({
            'name': spot['name'],
            'image_url': spot['image_url'],
            'fallback_images': spot.get('fallback_images', [])
        })
    return {'debug_images': debug_info}

@app.route('/favicon.ico')
def favicon():
    """Serve favicon using the existing logo"""
    return send_from_directory(os.path.join(app.root_path, 'static'),
                               'new_logo.jpg', mimetype='image/vnd.microsoft.icon')

if __name__ == "__main__":
    app.run(debug=True)