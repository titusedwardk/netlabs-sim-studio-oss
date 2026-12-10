"""Human-readable ISO 7816-4 / ETSI TS 102 221 status words."""
from __future__ import annotations

_STATUS = {
    '9000': 'Success', '6200': 'Warning: non-volatile memory unchanged',
    '6281': 'Returned data may be corrupted', '6282': 'End of file or record reached',
    '6283': 'Selected file disabled', '6284': 'Selected file terminated',
    '6300': 'Verification failed', '6400': 'Execution error; memory unchanged',
    '6500': 'Execution error; memory changed', '6581': 'Memory failure',
    '6700': 'Wrong length', '6881': 'Logical channel not supported',
    '6882': 'Secure messaging not supported', '6900': 'Command not allowed',
    '6981': 'Command incompatible with file structure',
    '6982': 'Security status not satisfied', '6983': 'Authentication method blocked',
    '6984': 'Referenced data invalidated', '6985': 'Conditions of use not satisfied',
    '6986': 'Command not allowed: no EF selected', '6987': 'Secure messaging objects missing',
    '6988': 'Incorrect secure messaging objects', '6989': 'Secure channel security not satisfied',
    '6a80': 'Incorrect command data', '6a81': 'Function not supported',
    '6a82': 'File not found', '6a83': 'Record not found', '6a84': 'Not enough memory',
    '6a85': 'Lc inconsistent with TLV structure', '6a86': 'Incorrect P1/P2',
    '6a87': 'Lc inconsistent with P1/P2', '6a88': 'Referenced data not found',
    '6b00': 'Wrong offset or parameters', '6d00': 'Instruction not supported',
    '6e00': 'Class not supported', '6f00': 'Technical problem; no precise diagnosis',
    '9300': 'SIM toolkit busy', '9804': 'Access conditions not fulfilled',
    '9840': 'Verification blocked', '9850': 'Maximum INCREASE value reached',
    '9862': 'Authentication MAC verification failed',
    '9863': 'Security session or association expired',
    '9864': 'Minimum UICC suspension time is too long',
}


def describe(sw: str) -> str:
    """Return a stable explanation, including dynamic retry/length values."""
    sw = sw.lower()
    if len(sw) == 4:
        if sw.startswith('63c'):
            try:
                return f'Verification failed; {int(sw[-1], 16)} attempts remaining'
            except ValueError:
                pass
        if sw.startswith(('61', '9f')):
            return f'Response data available ({sw[2:]} bytes, hex)'
        if sw.startswith('6c'):
            return f'Wrong Le; expected {sw[2:]} bytes (hex)'
        if sw.startswith('91'):
            return 'Success; proactive command pending'
    return _STATUS.get(sw, f'Card status {sw.upper()}')
