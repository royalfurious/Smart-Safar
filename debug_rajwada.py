#!/usr/bin/env python3
"""
Debug script to check why Rajwada Palace is not getting the correct historical significance
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from app import get_historical_significance, craft_narrative

def debug_rajwada():
    """Debug the Rajwada Palace issue"""
    
    print("=== Debugging Rajwada Palace Issue ===\n")
    
    # Test different variations of Rajwada
    variations = [
        "Rajwada Palace",
        "Rajwada",
        "rajwada palace",
        "rajwada",
        "RAJWADA PALACE"
    ]
    
    for variation in variations:
        print(f"Testing: '{variation}'")
        result = get_historical_significance(variation, "Indore", "Palace")
        print(f"Result: {result[:100]}...")
        print(f"Full result: {result}")
        print("-" * 50)
    
    # Test the exact scenario from the web app
    print("\n=== Testing craft_narrative function ===")
    props = {
        "name": "Rajwada Palace",
        "city": "Indore",
        "address_line2": "Indore City"
    }
    
    description, history, visitor_info, interesting_fact = craft_narrative(props, {}, "Tourist Sight")
    print(f"Description: {description}")
    print(f"History: {history}")
    print(f"Visitor Info: {visitor_info}")
    print(f"Interesting Fact: {interesting_fact}")

if __name__ == "__main__":
    debug_rajwada()