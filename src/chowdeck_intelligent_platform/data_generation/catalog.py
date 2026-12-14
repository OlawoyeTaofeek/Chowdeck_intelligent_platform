"""Static vocabularies for the synthetic data: names, phones, prices, cuisines, dishes.

Everything here is invented for the simulation. Name pools are common given
names and surnames for each market (no real people); dishes are generic.
Prices are written in NGN and converted with each market's PriceScale.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from decimal import Decimal

from .names import FEMALE_FIRST_NAMES, LAST_NAMES, MALE_FIRST_NAMES  # noqa: F401 (re-exported)

# =============================================================================
# People
# =============================================================================

# Name pools live in names.py, grouped by ethnic group. The flat per-country lists are
# re-exported above for code that needs a name without a person (restaurant names, owners).

EMAIL_DOMAINS = (
    ("gmail.com", 0.62),
    ("yahoo.com", 0.16),
    ("outlook.com", 0.09),
    ("icloud.com", 0.07),
    ("hotmail.com", 0.06),
)

# (calling code, national mobile prefixes, digits after the prefix)
PHONE_FORMATS: dict[str, tuple[str, tuple[str, ...], int]] = {
    "NG": (
        "+234",
        (
            "703",
            "706",
            "803",
            "806",
            "810",
            "813",
            "816",
            "903",
            "906",
            "703",
            "805",
            "807",
            "815",
            "905",
            "802",
            "808",
            "812",
            "701",
            "902",
            "907",
        ),
        7,
    ),
    "GH": ("+233", ("20", "24", "26", "27", "50", "54", "55", "59"), 7),
    "KE": ("+254", ("701", "710", "711", "712", "720", "722", "740", "757", "768", "110"), 6),
    "ZA": ("+27", ("60", "61", "62", "71", "72", "73", "76", "78", "79", "82", "83", "84"), 7),
    "RW": ("+250", ("72", "73", "78", "79"), 7),
    "UG": ("+256", ("70", "71", "74", "75", "76", "77", "78"), 7),
}


def phone_number(rng: random.Random, country_code: str) -> str:
    code, prefixes, digits = PHONE_FORMATS[country_code]
    return f"{code}{rng.choice(prefixes)}{rng.randrange(10**digits):0{digits}d}"


def email_slug(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


# =============================================================================
# Money
# =============================================================================


@dataclass(frozen=True, slots=True)
class PriceScale:
    """Converts a price written in NGN into a market's currency, rounded to a
    realistic price step (nobody sells jollof for GHS 61.37)."""

    factor: float
    step: Decimal


PRICE_SCALES: dict[str, PriceScale] = {
    "NG": PriceScale(1.0, Decimal(50)),
    "GH": PriceScale(0.017, Decimal("0.50")),
    "KE": PriceScale(0.17, Decimal(10)),
    "ZA": PriceScale(0.027, Decimal(1)),
    "RW": PriceScale(1.15, Decimal(100)),
    "UG": PriceScale(4.3, Decimal(500)),
}

PAYMENT_METHOD_WEIGHTS: dict[str, tuple[tuple[str, float], ...]] = {
    "NG": (("card", 0.42), ("bank_transfer", 0.30), ("wallet", 0.14), ("cash", 0.14)),
    "GH": (("mobile_money", 0.48), ("card", 0.24), ("wallet", 0.10), ("cash", 0.18)),
    "KE": (("mobile_money", 0.68), ("card", 0.18), ("wallet", 0.06), ("cash", 0.08)),
    "ZA": (("card", 0.74), ("wallet", 0.12), ("cash", 0.08), ("bank_transfer", 0.06)),
    "RW": (("mobile_money", 0.60), ("card", 0.20), ("wallet", 0.08), ("cash", 0.12)),
    "UG": (("mobile_money", 0.62), ("card", 0.14), ("wallet", 0.08), ("cash", 0.16)),
}
# Synthetic provider labels (not tied to any real company's systems).
PAYMENT_PROVIDERS: dict[str, tuple[str, ...]] = {
    "card": ("card_gateway_a", "card_gateway_b"),
    "bank_transfer": ("transfer_gateway_a", "transfer_gateway_b"),
    "mobile_money": ("momo_gateway_a", "momo_gateway_b"),
    "wallet": ("internal_wallet",),
}
PAYMENT_FAILURE_REASONS = (
    ("insufficient_funds", 0.38),
    ("card_declined", 0.22),
    ("issuer_unavailable", 0.12),
    ("timeout", 0.16),
    ("authentication_failed", 0.12),
)

PROMO_CODES: tuple[tuple[str, Decimal], ...] = (
    ("WELCOME20", Decimal("0.20")),
    ("LUNCH10", Decimal("0.10")),
    ("WEEKEND15", Decimal("0.15")),
    ("CHOW10", Decimal("0.10")),
    ("FEAST25", Decimal("0.25")),
)

# =============================================================================
# Restaurants and menus
# =============================================================================

# Restaurant mix per market. Keys must be valid chk_restaurants_cuisine_type values.
CUISINE_WEIGHTS: dict[str, tuple[tuple[str, float], ...]] = {
    "NG": (
        ("nigerian", 0.30),
        ("fast_food", 0.14),
        ("grills_bbq", 0.10),
        ("chinese", 0.07),
        ("continental", 0.07),
        ("bakery_pastries", 0.05),
        ("italian", 0.05),
        ("lebanese_middle_eastern", 0.04),
        ("seafood", 0.04),
        ("coffee_cafe", 0.03),
        ("breakfast_brunch", 0.03),
        ("desserts_ice_cream", 0.03),
        ("healthy_vegetarian", 0.02),
        ("drinks_smoothies", 0.02),
        ("indian", 0.01),
    ),
}
LOCAL_CUISINE_WEIGHTS = (
    ("other", 0.28),
    ("fast_food", 0.16),
    ("grills_bbq", 0.10),
    ("chinese", 0.07),
    ("continental", 0.08),
    ("bakery_pastries", 0.05),
    ("italian", 0.06),
    ("indian", 0.04),
    ("seafood", 0.04),
    ("coffee_cafe", 0.04),
    ("breakfast_brunch", 0.03),
    ("desserts_ice_cream", 0.02),
    ("healthy_vegetarian", 0.02),
    ("drinks_smoothies", 0.01),
)


def cuisine_weights(country_code: str) -> tuple[tuple[str, float], ...]:
    return CUISINE_WEIGHTS.get(country_code, LOCAL_CUISINE_WEIGHTS)


# (dish, category, price in NGN)
Dish = tuple[str, str, int]

DISHES: dict[str, tuple[Dish, ...]] = {
    "nigerian": (
        ("Jollof Rice and Chicken", "Mains", 3800),
        ("Fried Rice and Turkey", "Mains", 4800),
        ("Amala and Ewedu", "Swallow", 3000),
        ("Pounded Yam and Egusi", "Swallow", 4200),
        ("Eba and Okra Soup", "Swallow", 3200),
        ("Ofada Rice and Ayamase", "Mains", 4500),
        ("Asun", "Small Chops", 3500),
        ("Suya Platter", "Small Chops", 4000),
        ("Pepper Soup (Goat)", "Soups", 3800),
        ("Moi Moi", "Sides", 1000),
        ("Fried Plantain (Dodo)", "Sides", 900),
        ("Beans and Plantain", "Mains", 2500),
    ),
    "other": (  # local West/East/Southern African plates outside Nigeria
        ("Jollof Rice and Chicken", "Mains", 3600),
        ("Waakye Special", "Mains", 3000),
        ("Banku and Tilapia", "Mains", 5200),
        ("Fufu and Light Soup", "Swallow", 3800),
        ("Red Red with Plantain", "Mains", 2600),
        ("Kelewele", "Sides", 1200),
        ("Nyama Choma", "Grills", 5500),
        ("Ugali and Sukuma Wiki", "Mains", 2200),
        ("Pilau", "Mains", 3000),
        ("Chapati", "Sides", 600),
        ("Bunny Chow", "Mains", 4200),
        ("Rolex Wrap", "Mains", 1800),
    ),
    "fast_food": (
        ("Classic Beef Burger", "Burgers", 4500),
        ("Chicken Burger", "Burgers", 4200),
        ("Crispy Chicken Wings", "Chicken", 3800),
        ("Fried Chicken Bucket", "Chicken", 9500),
        ("Chicken Shawarma", "Wraps", 3200),
        ("Beef Shawarma", "Wraps", 3400),
        ("Loaded Fries", "Sides", 2500),
        ("French Fries", "Sides", 1500),
        ("Hot Dog", "Mains", 2200),
        ("Chicken Nuggets", "Chicken", 2800),
        ("Club Sandwich", "Mains", 3500),
        ("Onion Rings", "Sides", 1600),
    ),
    "grills_bbq": (
        ("Grilled Chicken (Half)", "Grills", 6500),
        ("BBQ Beef Ribs", "Grills", 9800),
        ("Grilled Croaker Fish", "Grills", 8500),
        ("Peppered Gizzard", "Small Chops", 3200),
        ("Chicken Suya Skewers", "Grills", 3600),
        ("Grilled Turkey Wings", "Grills", 5800),
        ("Barbecue Platter", "Platters", 18000),
        ("Grilled Corn", "Sides", 900),
        ("Coleslaw", "Sides", 1000),
        ("Yam Fries", "Sides", 1500),
    ),
    "chinese": (
        ("Sweet and Sour Chicken", "Mains", 5500),
        ("Beef in Black Bean Sauce", "Mains", 6200),
        ("Egg Fried Rice", "Rice and Noodles", 3500),
        ("Chicken Chow Mein", "Rice and Noodles", 4800),
        ("Spring Rolls", "Starters", 2500),
        ("Kung Pao Chicken", "Mains", 5800),
        ("Prawn Crackers", "Starters", 1500),
        ("Hot and Sour Soup", "Soups", 2800),
        ("Singapore Noodles", "Rice and Noodles", 5000),
        ("Dim Sum Basket", "Starters", 4200),
    ),
    "continental": (
        ("Grilled Salmon", "Mains", 14500),
        ("Beef Steak and Mash", "Mains", 13500),
        ("Chicken Alfredo", "Pasta", 7800),
        ("Caesar Salad", "Salads", 5200),
        ("Fish and Chips", "Mains", 7500),
        ("Lamb Chops", "Mains", 15500),
        ("Creamy Mushroom Soup", "Soups", 4200),
        ("Club Sandwich", "Mains", 4800),
        ("Chicken Pot Pie", "Mains", 6200),
        ("Garlic Bread", "Sides", 2200),
    ),
    "italian": (
        ("Margherita Pizza", "Pizza", 6500),
        ("Pepperoni Pizza", "Pizza", 7800),
        ("BBQ Chicken Pizza", "Pizza", 8200),
        ("Spaghetti Bolognese", "Pasta", 6000),
        ("Penne Arrabbiata", "Pasta", 5500),
        ("Lasagna", "Pasta", 7200),
        ("Seafood Linguine", "Pasta", 9800),
        ("Garlic Bread", "Sides", 2200),
        ("Tiramisu", "Desserts", 3800),
        ("Bruschetta", "Starters", 3000),
    ),
    "indian": (
        ("Butter Chicken", "Curries", 7200),
        ("Chicken Tikka Masala", "Curries", 7000),
        ("Lamb Rogan Josh", "Curries", 8800),
        ("Vegetable Biryani", "Rice", 5200),
        ("Chicken Biryani", "Rice", 6800),
        ("Garlic Naan", "Breads", 1500),
        ("Samosas", "Starters", 2200),
        ("Paneer Tikka", "Starters", 4800),
        ("Dal Makhani", "Curries", 4500),
        ("Mango Lassi", "Drinks", 2200),
    ),
    "lebanese_middle_eastern": (
        ("Chicken Shawarma Plate", "Mains", 5500),
        ("Mixed Grill", "Grills", 12500),
        ("Falafel Wrap", "Wraps", 3500),
        ("Hummus with Pita", "Mezze", 2800),
        ("Tabbouleh", "Mezze", 2500),
        ("Lamb Kofta", "Grills", 7500),
        ("Fattoush Salad", "Salads", 3200),
        ("Baba Ganoush", "Mezze", 2800),
        ("Kibbeh", "Mezze", 3000),
        ("Baklava", "Desserts", 2500),
    ),
    "seafood": (
        ("Grilled Tilapia", "Mains", 8000),
        ("Peppered Prawns", "Mains", 9500),
        ("Seafood Okra", "Soups", 8500),
        ("Calamari Rings", "Starters", 5500),
        ("Catfish Pepper Soup", "Soups", 6500),
        ("Seafood Fried Rice", "Rice", 7500),
        ("Lobster Tail", "Mains", 22000),
        ("Fish Tacos", "Mains", 5800),
        ("Crab Cakes", "Starters", 6200),
        ("Garlic Butter Mussels", "Mains", 9000),
    ),
    "bakery_pastries": (
        ("Meat Pie", "Pastries", 1200),
        ("Sausage Roll", "Pastries", 1000),
        ("Chicken Pie", "Pastries", 1300),
        ("Croissant", "Pastries", 1500),
        ("Chocolate Cake Slice", "Cakes", 2500),
        ("Red Velvet Cake Slice", "Cakes", 2800),
        ("Doughnut", "Pastries", 700),
        ("Banana Bread", "Breads", 2200),
        ("Fish Roll", "Pastries", 900),
        ("Cinnamon Roll", "Pastries", 1800),
    ),
    "desserts_ice_cream": (
        ("Vanilla Ice Cream", "Ice Cream", 2500),
        ("Chocolate Sundae", "Ice Cream", 3800),
        ("Waffles and Ice Cream", "Desserts", 4500),
        ("Brownie", "Desserts", 2200),
        ("Cheesecake Slice", "Desserts", 3500),
        ("Milkshake", "Drinks", 3200),
        ("Frozen Yogurt", "Ice Cream", 3000),
        ("Parfait", "Desserts", 2800),
        ("Churros", "Desserts", 2600),
        ("Banana Split", "Ice Cream", 4200),
    ),
    "coffee_cafe": (
        ("Cappuccino", "Coffee", 2800),
        ("Latte", "Coffee", 3000),
        ("Americano", "Coffee", 2200),
        ("Iced Mocha", "Coffee", 3500),
        ("Chai Latte", "Tea", 2800),
        ("Avocado Toast", "Food", 4500),
        ("Chicken Panini", "Food", 4800),
        ("Blueberry Muffin", "Bakes", 1800),
        ("Croissant", "Bakes", 1500),
        ("Iced Tea", "Tea", 1800),
    ),
    "breakfast_brunch": (
        ("Full English Breakfast", "Breakfast", 7500),
        ("Pancake Stack", "Breakfast", 4500),
        ("Akara and Pap", "Breakfast", 1800),
        ("Yam and Egg Sauce", "Breakfast", 3200),
        ("French Toast", "Breakfast", 3800),
        ("Omelette", "Breakfast", 2800),
        ("Chicken and Waffles", "Brunch", 6500),
        ("Eggs Benedict", "Brunch", 6200),
        ("Granola Bowl", "Breakfast", 3500),
        ("Breakfast Burrito", "Brunch", 4800),
    ),
    "healthy_vegetarian": (
        ("Quinoa Salad", "Salads", 5200),
        ("Chicken Avocado Salad", "Salads", 5800),
        ("Veggie Wrap", "Wraps", 3800),
        ("Buddha Bowl", "Bowls", 5500),
        ("Grilled Vegetable Platter", "Mains", 4800),
        ("Lentil Soup", "Soups", 3200),
        ("Fruit Bowl", "Bowls", 2800),
        ("Green Smoothie", "Drinks", 2800),
        ("Stuffed Peppers", "Mains", 4500),
        ("Tofu Stir Fry", "Mains", 5000),
    ),
    "drinks_smoothies": (
        ("Mango Smoothie", "Smoothies", 2800),
        ("Berry Blast Smoothie", "Smoothies", 3200),
        ("Fresh Orange Juice", "Juices", 2200),
        ("Pineapple Ginger Juice", "Juices", 2200),
        ("Zobo", "Local Drinks", 1000),
        ("Chapman", "Mocktails", 2500),
        ("Tiger Nut Drink", "Local Drinks", 1500),
        ("Watermelon Juice", "Juices", 2000),
        ("Protein Shake", "Smoothies", 3800),
        ("Iced Coffee", "Coffee", 2600),
    ),
}
DISHES["asian_other"] = DISHES["chinese"]

SIDE_DISHES: tuple[Dish, ...] = (
    ("Bottled Water", "Drinks", 300),
    ("Soft Drink (Can)", "Drinks", 600),
    ("Fresh Juice", "Drinks", 1500),
    ("Malt Drink", "Drinks", 700),
    ("Extra Chicken", "Extras", 2000),
    ("Extra Plantain", "Extras", 800),
    ("Coleslaw", "Sides", 900),
    ("Side Salad", "Sides", 1200),
)

# (suffix, price multiplier). The first entry is the plain dish.
VARIANTS: tuple[tuple[str, float], ...] = (
    ("", 1.0),
    ("Large", 1.45),
    ("Combo", 1.55),
    ("Family Size", 2.7),
    ("Mini", 0.65),
    ("Spicy", 1.05),
    ("Special", 1.3),
    ("Double", 1.85),
)

RESTAURANT_NAME_PATTERNS: dict[str, tuple[str, ...]] = {
    "nigerian": (
        "Mama {n} Kitchen",
        "{n}'s Buka",
        "Iya {n} Foods",
        "The {p} Pot",
        "{p} Amala Spot",
    ),
    "other": ("Auntie {n}'s Kitchen", "{p} Chop Bar", "{n}'s Local Plates", "The {p} Pot"),
    "fast_food": ("{p} Burger Co.", "{n}'s Chicken Shack", "{p} Bites", "Quick {p}"),
    "grills_bbq": ("{p} Grill House", "{n}'s Smokehouse", "{p} Suya Spot", "Fire & {p}"),
    "chinese": ("Golden {p}", "{p} Dragon", "Jade {p} Kitchen", "Lucky {p}"),
    "continental": ("The {p} Table", "{p} Bistro", "Cafe {n}", "{p} Kitchen & Bar"),
    "italian": ("{p} Pizzeria", "Trattoria {n}", "Bella {p}", "{n}'s Pasta House"),
    "indian": ("{p} Spice", "Taste of {p}", "Masala {p}", "{n}'s Curry House"),
    "lebanese_middle_eastern": ("{p} Shawarma", "Cedar {p}", "{p} Mezze House"),
    "seafood": ("{p} Catch", "The {p} Fishery", "{n}'s Seafood Shack"),
    "bakery_pastries": ("{p} Bakery", "{n}'s Bakehouse", "Crumbs {p}", "{p} Pastry Co."),
    "desserts_ice_cream": ("{p} Scoops", "Sweet {p}", "{n}'s Creamery"),
    "coffee_cafe": ("{p} Coffee", "{p} Roasters", "Cafe {p}", "{n}'s Brew"),
    "breakfast_brunch": ("{p} Brunch Club", "Sunny {p}", "{n}'s Breakfast Bar"),
    "healthy_vegetarian": ("Green {p}", "{p} Bowls", "Fresh {p} Kitchen"),
    "drinks_smoothies": ("{p} Juice Bar", "Squeeze {p}", "{p} Smoothies"),
    "asian_other": ("{p} Noodle Bar", "Wok {p}", "{p} Asian Kitchen"),
}
NAME_PARTS = (
    "Palm",
    "Urban",
    "Royal",
    "Savannah",
    "Coastal",
    "Sunset",
    "Harbour",
    "Golden",
    "Island",
    "Highland",
    "Lagoon",
    "Baobab",
    "Mango",
    "Pepper",
    "Citrus",
    "Ember",
    "Kola",
    "Cocoa",
    "Velvet",
    "Crown",
    "Metro",
    "Ivory",
    "Oasis",
    "Unity",
    "Heritage",
    "Delta",
    "Summit",
)

# Real restaurant brands per market: (brand, cuisine_type, weight). A share of each city's
# restaurants are branches of these, named after their neighborhood ("Chicken Republic Yaba");
# the rest are our own fictional kitchens (RESTAURANT_NAME_PATTERNS).
# The DATA IS SYNTHETIC: orders, ratings and reviews attached to these names are generated and
# say nothing about the real businesses. Weight = rough relative footprint in the market.
BRAND_SHARE = 0.5

RESTAURANT_BRANDS: dict[str, tuple[tuple[str, str, float], ...]] = {
    "NG": (
        ("Chicken Republic", "fast_food", 3.0),
        ("KFC", "fast_food", 2.0),
        ("Sweet Sensation", "fast_food", 1.5),
        ("The Place", "nigerian", 1.5),
        ("Item 7 Go", "nigerian", 1.0),
        ("Iya Moria", "nigerian", 0.8),
        ("Mega Chicken", "fast_food", 1.0),
        ("Tantalizers", "fast_food", 1.0),
        ("Kilimanjaro", "fast_food", 1.2),
        ("Domino's Pizza", "italian", 1.5),
        ("Mr Bigg's", "fast_food", 0.8),
        ("Bukka Hut", "nigerian", 1.0),
        ("Ofada Boy", "nigerian", 0.6),
        ("Yellow Chilli", "nigerian", 0.6),
        ("Nkoyo", "nigerian", 0.5),
        ("Pizza Hut", "italian", 0.8),
        ("Debonairs Pizza", "italian", 0.8),
        ("Burger King", "fast_food", 0.6),
        ("Cold Stone Creamery", "desserts_ice_cream", 0.8),
        ("Krispy Kreme", "bakery_pastries", 0.5),
        ("Cafe Neo", "coffee_cafe", 0.6),
    ),
    "GH": (
        ("Papaye", "fast_food", 2.0),
        ("Pizzaman Chickenman", "fast_food", 2.0),
        ("KFC", "fast_food", 1.5),
        ("Chicken Republic", "fast_food", 1.0),
        ("Starbites", "continental", 1.0),
        ("Marwako", "lebanese_middle_eastern", 1.0),
    ),
    "KE": (
        ("Java House", "coffee_cafe", 2.0),
        ("Artcaffé", "coffee_cafe", 1.5),
        ("Kenchic", "fast_food", 1.5),
        ("Pizza Inn", "italian", 1.5),
        ("Chicken Inn", "fast_food", 1.5),
        ("KFC", "fast_food", 1.5),
    ),
    "ZA": (
        ("Nando's", "grills_bbq", 2.0),
        ("Steers", "fast_food", 1.5),
        ("Wimpy", "breakfast_brunch", 1.5),
        ("Spur", "grills_bbq", 1.5),
        ("Debonairs Pizza", "italian", 1.5),
        ("Chicken Licken", "fast_food", 1.5),
        ("Ocean Basket", "seafood", 1.0),
    ),
    "RW": (
        ("Java House", "coffee_cafe", 1.5),
        ("Pili Pili", "grills_bbq", 1.0),
        ("Meze Fresh", "other", 1.0),
        ("Endiro Coffee", "coffee_cafe", 1.0),
    ),
    "UG": (
        ("Café Javas", "coffee_cafe", 2.0),
        ("Java House", "coffee_cafe", 1.0),
        ("Endiro Coffee", "coffee_cafe", 1.0),
    ),
}
