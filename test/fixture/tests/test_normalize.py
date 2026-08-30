from ticker.normalize import normalize_ticker, vendor_symbol


def test_plain_symbol_is_upper_cased():
    assert normalize_ticker(" shop ") == "SHOP"


def test_unknown_suffix_is_dropped():
    assert normalize_ticker("SHOP.XYZZY") == "SHOP"


def test_exchange_suffix_is_preserved():
    assert normalize_ticker("SHOP.TO") == "SHOP.TO"


def test_vendor_symbol_yfinance():
    assert vendor_symbol("shop", "yfinance") == "SHOP"


def test_vendor_symbol_alpha_vantage():
    assert vendor_symbol("shop", "alpha_vantage") == "SHOP"
