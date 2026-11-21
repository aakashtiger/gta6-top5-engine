"""First-party platform publishing and performance collection.

This package is our own thin client over official APIs. It deliberately does
not host a scheduler UI, does not call paid aggregators, and never extracts
browser cookies or session tokens. Credentials live outside git in secrets/.
"""
