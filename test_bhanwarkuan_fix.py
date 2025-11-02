#!/usr/bin/env python3
"""
Test script specifically for Bhanwarkuan Square issue
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app import get_historical_significance, craft_narrative

def test_bhanwarkuan_fix():
    """Test the specific fix for Bhanwarkuan Square"""
    
    print("=== Testing Bhanwarkuan Square Fix ===\n")
    
    # Test the exact case mentioned by user
    print("1. Testing 'Bhanwarkuan Square' in Indore:")
    historical_sig = get_historical_significance("Bhanwarkuan Square", "Indore", "Commercial Area")
    print(f"Result: {historical_sig}\n")
    
    # Test variations
    print("2. Testing 'Bhanwarkuan' in Indore:")
    historical_sig = get_historical_significance("Bhanwarkuan", "Indore", "Commercial Area")
    print(f"Result: {historical_sig}\n")
    
    print("3. Testing 'bhanwarkuan square' (lowercase) in Indore:")
    historical_sig = get_historical_significance("bhanwarkuan square", "Indore", "Commercial Area")
    print(f"Result: {historical_sig}\n")
    
    # Test craft_narrative with mock data for Bhanwarkuan Square
    print("4. Testing craft_narrative with Bhanwarkuan Square:")
    props = {
        "name": "Bhanwarkuan Square",
        "city": "Indore",
        "address_line2": "Indore, Madhya Pradesh"
    }
    description, history, visitor_info, interesting_fact = craft_narrative(props, {}, "Commercial Area")
    print(f"Generated History: {history}\n")
    
    # Test other Indore places to ensure they're all unique
    indore_places = [
        "Rajwada",
        "Lal Bagh Palace", 
        "Krishna Pura Chatry",
        "Sarafa Bazaar",
        "Khajrana Ganesh Temple"
    ]
    
    print("5. Testing other Indore places for uniqueness:")
    histories = []
    for place in indore_places:
        history = get_historical_significance(place, "Indore", "Heritage Site")
        histories.append(history[:100])
        print(f"{place}: {history[:100]}...")
    
    # Check uniqueness
    unique_histories = set(histories)
    print(f"\nUniqueness check: {len(unique_histories)}/{len(histories)} unique descriptions")
    
    if "Bhanwarkuan Square is a major commercial and cultural hub" in historical_sig:
        print("✅ SUCCESS: Bhanwarkuan Square now has specific historical information!")
    else:
        print("❌ ISSUE: Still showing generic fallback")
    
    print("\n=== Test Complete ===")

if __name__ == "__main__":
    test_bhanwarkuan_fix()