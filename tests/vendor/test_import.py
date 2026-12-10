import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from netlabs_sim_studio.api import AdmFormat
from netlabs_sim_studio.vendor import parse_csv
from netlabs_sim_studio.vendor.csv_import import VendorImportError
from netlabs_sim_studio.vendor.eastcompeace import parse_output_file

ICCID = "8925620000000000001"
KEY = "000102030405060708090a0b0c0d0e0f"


def test_generic_csv(tmp_path):
    path = tmp_path / "synthetic.csv"
    path.write_text(f"ICCID;IMSI;K;OP_C;ADM;PIN1;KIC\n{ICCID};001010000000001;{KEY};{KEY};SYNTHADM;1234;{KEY}\n")
    entry, = parse_csv(path)
    assert entry.ki == KEY and entry.adm1 == "SYNTHADM"
    assert entry.extra == {"KIC": KEY}


def test_mapping_and_redacted_error(tmp_path):
    path = tmp_path / "synthetic.csv"
    path.write_text(f"Card number,K\n{ICCID},invalid-secret\n")
    with pytest.raises(VendorImportError, match="No ICCID"):
        parse_csv(path)
    with pytest.raises(VendorImportError) as error:
        parse_csv(path, {"iccid": "Card number"})
    assert "invalid-secret" not in str(error.value)


@pytest.mark.parametrize("separator", [",", "\t", " "])
def test_eastcompeace_synthetic_aes(separator, tmp_path):
    encryptor = Cipher(algorithms.AES(bytes.fromhex(KEY)), modes.ECB()).encryptor()
    encrypted = (encryptor.update(bytes.fromhex(KEY)) + encryptor.finalize()).hex()
    path = tmp_path / "synthetic.out"
    path.write_text("Synthetic vendor output\nK4 = " + KEY + "\n" +
                    separator.join(["ICCID", "IMSI", "encrypted_ki", "encrypted_opc", "ADM1"]) + "\n" +
                    separator.join([ICCID, "001010000000001", encrypted, encrypted, "SYNTHADM"]) + "\n")
    entry, = parse_output_file(path)
    assert entry.ki == KEY and entry.opc == KEY
    assert entry.adm_format == AdmFormat.ASCII_UPPER


def test_duplicate_iccid_rejected(tmp_path):
    path = tmp_path / "synthetic.csv"
    path.write_text(f"ICCID,KI\n{ICCID},{KEY}\n{ICCID},{KEY}\n")
    with pytest.raises(VendorImportError, match="duplicate"):
        parse_csv(path)


def test_missing_k4_and_truncated_rows(tmp_path):
    path = tmp_path / "synthetic.csv"
    path.write_text(f"ICCID,KI,OPC\n{ICCID},{KEY}\n")
    with pytest.raises(VendorImportError, match="K4"):
        parse_output_file(path)
    with pytest.raises(VendorImportError, match="number of columns"):
        parse_csv(path)


def test_generic_csv_multiline_note_and_ambiguous_headers(tmp_path):
    path = tmp_path / "synthetic.csv"
    path.write_text(f'ICCID,Note\n{ICCID},"first line\nsecond line"\n')
    assert parse_csv(path)[0].note == "first line\nsecond line"
    path.write_text(f"ICCID,OP-C,OP_C\n{ICCID},{KEY},{KEY}\n")
    with pytest.raises(VendorImportError, match="ambiguous"):
        parse_csv(path)
