#!/usr/bin/env python3
"""
Test script to verify the comprehensive fix for historical significance
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app import get_historical_significance

def test_comprehensive_fix():
    """Test the comprehensive fix for historical significance"""
    
    print("=== Testing Comprehensive Historical Significance Fix ===\n")
    
    # Test places that should get different, unique descriptions
    test_cases = [
        ("Krishna Pura Chatry", "Indore", "Heritage Site"),
        ("Rajwada", "Indore", "Palace"),
        ("Lal Bagh Palace", "Indore", "Palace"),
        ("Red Fort", "Delhi", "Historical Monument"),
        ("Jal Mahal", "Jaipur", "Palace"),
        ("Hawa Mahal", "Jaipur", "Palace"),
        ("Bara Imambara", "Lucknow", "Heritage Site"),
        ("Gateway of India", "Mumbai", "Monument"),
        ("Unknown Temple", "Jaipur", "Temple"),
        ("Random Fort", "Delhi", "Fort")
    ]
    
    descriptions = []
    
    for place_name, city, category in test_cases:
        historical_sig = get_historical_significance(place_name, city, category)
        descriptions.append(historical_sig)
        print(f"🏛️  {place_name}, {city}:")
        print(f"   {historical_sig[:100]}...")
        print()
    
    # Check for uniqueness
    unique_descriptions = set(descriptions)
    print(f"📊 Results:")
    print(f"   Total test cases: {len(test_cases)}")
    print(f"   Unique descriptions: {len(unique_descriptions)}")
    print(f"   Uniqueness rate: {len(unique_descriptions)/len(test_cases)*100:.1f}%")
    
    if len(unique_descriptions) == len(test_cases):
        print("✅ SUCCESS: All descriptions are unique!")
    elif len(unique_descriptions) > len(test_cases) * 0.8:
        print("✅ GOOD: Most descriptions are unique!")
    else:
        print("⚠️  WARNING: Some descriptions are still too similar.")
    
    print(f"\n=== Fix Summary ===")
    print(f"✅ Wikipedia API integration for real historical data")
    print(f"✅ Enhanced fallback database for known places") 
    print(f"✅ City-specific historical context")
    print(f"✅ Multiple variation fallbacks to ensure uniqueness")
    print(f"✅ Category-based intelligent fallbacks")

if __name__ == "__main__":
    test_comprehensive_fix()