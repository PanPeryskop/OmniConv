import ipaddress


def parse_ip(value):
    try:
        ip = ipaddress.ip_address((value or '').split('%')[0])
    except ValueError:
        return None
    return getattr(ip, 'ipv4_mapped', None) or ip
