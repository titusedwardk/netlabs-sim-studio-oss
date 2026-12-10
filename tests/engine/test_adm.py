import pytest
from netlabs_sim_studio.api import AdmFormat
from netlabs_sim_studio.engine import adm
from netlabs_sim_studio.engine.sw import describe


@pytest.mark.parametrize('text,fmt,expected', [
    ('12345678', AdmFormat.ASCII, b'12345678'),
    ('abc', AdmFormat.ASCII, b'abc' + b'\xff' * 5),
    ('abcd1234', AdmFormat.ASCII_UPPER, b'ABCD1234'),
    ('00112233aAbBcCdD', AdmFormat.HEX, bytes.fromhex('00112233aabbccdd')),
])
def test_encodings(text, fmt, expected):
    assert adm.encode(text, fmt) == expected
    assert adm.preview(text, fmt) == '00 20 00 0A 08 ' + ' '.join(['**'] * 8)


@pytest.mark.parametrize('text,fmt', [
    ('00', AdmFormat.HEX), ('z' * 16, AdmFormat.HEX),
    ('123456789', AdmFormat.ASCII), ('é', AdmFormat.ASCII),
    ('ſ', AdmFormat.ASCII_UPPER), ('', AdmFormat.ASCII),
])
def test_invalid(text, fmt):
    with pytest.raises(ValueError):
        adm.encode(text, fmt)


def test_storage():
    adm.remember('12345', AdmFormat.ASCII_UPPER)
    assert adm.known_format('12345') == AdmFormat.ASCII_UPPER
    assert adm.known_format('999') is None
    with pytest.raises(ValueError):
        adm.remember('../escape', AdmFormat.ASCII)


@pytest.mark.parametrize('sw,count', [('63c0', 0), ('63cA', 10), ('6f00', None), ('9000', None)])
def test_retry(sw, count):
    assert adm.remaining(sw) == count
    assert describe(sw)


@pytest.mark.parametrize('sw,text', [
    ('63c3', '3 attempts remaining'), ('6982', 'Security status'),
    ('6983', 'blocked'), ('6a82', 'File not found'), ('6f00', 'Technical problem'),
    ('9862', 'MAC'), ('9863', 'expired'), ('9864', 'suspension'),
    ('610a', 'Response data'), ('6c10', 'Wrong Le'), ('9100', 'proactive'),
])
def test_status_words(sw, text):
    assert text in describe(sw)
