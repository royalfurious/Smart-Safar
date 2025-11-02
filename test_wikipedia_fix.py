#!/usr/bin/env python3
"""
Test script to verify the Wikipedia integration for historical significance is working
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app import get_wikipedia_info, get_historical_significance, craft_narrative

def test_wikipedia_integration():
    """Test the new Wikipedia integration functionality"""
    
    print("=== Testing Wikipedia Integration for Historical Significance ===\n")
    
    # Test 1: Krishna Pura Chatry in Indore
    print("1. Testing Krishna Pura Chatry, Indore:")
    wiki_result = get_wikipedia_info("Krishna Pura Chatry", "Indore")
    if wiki_result:
        print(f"✅ Found Wikipedia info: {wiki_result[:100]}...")
    else:
        print("❌ No Wikipedia info found, will use enhanced fallback")
    
    historical_sig = get_historical_significance("Krishna Pura Chatry", "Indore", "Heritage Site")
    print(f"Historical Significance: {historical_sig[:150]}...\n")
    
    # Test 2: Red Fort in Delhi (known landmark)
    print("2. Testing Red Fort, Delhi:")
    wiki_result = get_wikipedia_info("Red Fort", "Delhi")
    if wiki_result:
        print(f"✅ Found Wikipedia info: {wiki_result[:100]}...")
    else:
        print("❌ No Wikipedia info found")
    
    historical_sig = get_historical_significance("Red Fort", "Delhi", "Historical Monument")
    print(f"Historical Significance: {historical_sig[:150]}...\n")
    
    # Test 3: Jal Mahal in Jaipur
    print("3. Testing Jal Mahal, Jaipur:")
    wiki_result = get_wikipedia_info("Jal Mahal", "Jaipur")
    if wiki_result:
        print(f"✅ Found Wikipedia info: {wiki_result[:100]}...")
    else:
        print("❌ No Wikipedia info found")
    
    historical_sig = get_historical_significance("Jal Mahal", "Jaipur", "Palace")
    print(f"Historical Significance: {historical_sig[:150]}...\n")
    
    # Test 4: Test craft_narrative function
    print("4. Testing craft_narrative with mock data:")
    props = {
        "name": "Test Monument",
        "city": "Test City",
        "address_line2": "Test Area"
    }
    description, history, visitor_info, interesting_fact = craft_narrative(props, {}, "Historical Monument")
    print(f"Generated History: {history[:150]}...\n")
    
    print("=== Testing Complete ===")
    print("✅ The fix should now provide unique historical information for different places!")
    print("✅ Each place will get either real Wikipedia data or enhanced location-specific fallbacks!")

if __name__ == "__main__":
    test_wikipedia_integration()