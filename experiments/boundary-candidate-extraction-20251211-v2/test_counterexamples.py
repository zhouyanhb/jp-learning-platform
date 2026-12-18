#!/usr/bin/env python3
"""Test counterexample cases for numeric label screening."""

import sys
sys.path.insert(0, '/Users/vicky/code/language/jp-learning-platform/experiments/boundary-candidate-extraction-20251211-v2')

from screen_noun_ending_candidates import is_standalone_numeric_label

test_cases = [
    ("5番", "普通正文", "standalone|not_label", "should_exclude"),
    ("普通正文", "6番", "not_label|standalone", "should_exclude"),
    ("５番", "普通正文", "standalone|not_label", "should_exclude"),
    ("第5番", "普通正文", "standalone|not_label", "should_exclude"),
    ("5番のバス", "遅れました", "prefix_in_text|not_label", "should_include"),
]

print("Testing counterexamples for numeric label screening\n")
print("=" * 80)

all_passed = True
for left_text, right_text, expected_cats, action in test_cases:
    is_label_left, cat_left = is_standalone_numeric_label(left_text)
    is_label_right, cat_right = is_standalone_numeric_label(right_text)
    
    actual_cats = f"{cat_left}|{cat_right}"
    
    # Determine action based on new OR logic
    has_standalone_left = is_label_left and cat_left == 'standalone'
    has_standalone_right = is_label_right and cat_right == 'standalone'
    should_exclude = has_standalone_left or has_standalone_right
    
    actual_action = "should_exclude" if should_exclude else "should_include"
    
    passed = (actual_cats == expected_cats and actual_action == action)
    
    print(f"\nTest: {left_text!r} | {right_text!r}")
    print(f"  Expected categories: {expected_cats}")
    print(f"  Actual categories:   {actual_cats}")
    print(f"  Expected action:     {action}")
    print(f"  Actual action:       {actual_action}")
    print(f"  Status: {'✓ PASS' if passed else '✗ FAIL'}")
    
    if not passed:
        all_passed = False

print("\n" + "=" * 80)
if all_passed:
    print("All counterexamples passed!")
else:
    print("Some counterexamples failed!")
    sys.exit(1)
