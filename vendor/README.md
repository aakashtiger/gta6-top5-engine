# Reviewed integration

reddit-universal-scraper is a shallow checkout of https://github.com/ksanjeev284/reddit-universal-scraper at commit 6ff956bb009f769204c31b9978ee9c6bee28114b (MIT license retained in the checkout). The workflow uses scraper/reddit_client.py and config.py through reddit_adapter.py. It does not run the repository's dashboard, notification integrations, extension installer, or proxy tools. The current client requires approved OAuth API credentials. Its browser-export schema is also supported, preserving null scores rather than coercing them to zero.

Do not update this checkout automatically during daily production. Review and test dependency changes explicitly.
