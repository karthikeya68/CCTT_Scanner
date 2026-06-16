import os
import sys
import socket
import select
import xml.etree.ElementTree as ET
import uuid
import json
import re
import time
import ipaddress
from concurrent.futures import ThreadPoolExecutor, as_completed
import subprocess
import webview

def get_mac_address(ip):
    try:
        # Force the OS to resolve ARP by attempting a quick socket connect
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.05)
            s.connect_ex((ip, 80))
            s.close()
        except:
            pass
            
        output = subprocess.check_output(["arp", "-a", ip], creationflags=subprocess.CREATE_NO_WINDOW).decode('utf-8', errors='ignore')
        match = re.search(r'([0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2})', output)
        if match:
            return match.group(1).replace('-', ':').upper()
    except Exception as e:
        print(f"Error getting MAC for {ip}: {e}")
    return "N/A"

def get_default_gateway():
    try:
        output = subprocess.check_output(["route", "print", "0.0.0.0"], creationflags=subprocess.CREATE_NO_WINDOW).decode('utf-8', errors='ignore')
        for line in output.splitlines():
            parts = line.strip().split()
            if len(parts) >= 5 and parts[0] == '0.0.0.0':
                return parts[2]
    except Exception as e:
        print(f"Error getting gateway: {e}")
    return None

def get_gateway_for_ip(ip):
    gw = get_default_gateway()
    if gw and gw != 'On-link' and gw.split('.')[0] == ip.split('.')[0]:
        return gw
    try:
        parts = ip.split('.')
        return f"{parts[0]}.{parts[1]}.{parts[2]}.1"
    except:
        return "192.168.1.1"

def get_local_ips():
    ips = []
    try:
        hostname = socket.gethostname()
        for ip in socket.gethostbyname_ex(hostname)[2]:
            if ip not in ips and not ip.startswith('127.'):
                ips.append(ip)
    except:
        pass
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None):
            if info[0] == socket.AF_INET:
                ip = info[4][0]
                if ip not in ips and not ip.startswith('127.'):
                    ips.append(ip)
    except Exception as e:
        print("SADP/ONVIF Debug: Error querying hostname IPs:", e)
        
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        primary_ip = s.getsockname()[0]
        if primary_ip not in ips and not primary_ip.startswith('127.'):
            ips.append(primary_ip)
        s.close()
    except:
        pass
        
    if not ips:
        ips = ['0.0.0.0']
    return ips

def get_ips_from_range(start_ip, end_ip):
    try:
        start = ipaddress.IPv4Address(start_ip.strip())
        end = ipaddress.IPv4Address(end_ip.strip())
        ips = []
        curr = start
        while curr <= end:
            ips.append(str(curr))
            curr += 1
        return ips
    except Exception as e:
        print(f"CCTV Scan Range Parse Error: {e}")
        return []

class ScannerAPI:
    def __init__(self):
        self.window = None
        self.cancel_scan = False

    def set_window(self, window):
        self.window = window

    def stop_scan(self):
        print("CCTV Scan: Stop signal received.")
        self.cancel_scan = True
        return True

    def save_file_dialog(self, default_filename, file_ext):
        if not self.window:
            return None
        desc = "Document"
        if file_ext == "xlsx":
            desc = "Excel Spreadsheet"
        elif file_ext == "pdf":
            desc = "PDF Document"
        elif file_ext == "csv":
            desc = "CSV Comma-Separated Values"
        elif file_ext == "json":
            desc = "JSON Data File"
        file_filter = f"{desc} (*.{file_ext})"
        try:
            result = self.window.create_file_dialog(
                webview.SAVE_DIALOG,
                save_filename=default_filename,
                file_types=(file_filter,)
            )
            if isinstance(result, list) or isinstance(result, tuple):
                return result[0] if result else None
            return result
        except Exception as e:
            print("CCTV Scan: Error in save_file_dialog:", e)
            return None

    def save_file_content(self, file_path, base64_content):
        import base64
        try:
            if "," in base64_content:
                base64_content = base64_content.split(",")[1]
            file_bytes = base64.b64decode(base64_content)
            with open(file_path, "wb") as f:
                f.write(file_bytes)
            return True
        except Exception as e:
            print(f"CCTV Scan: Error saving file content to {file_path}: {e}")
            return str(e)

    def get_initial_subnet(self):
        # Determine the primary active interface network to auto-populate IP range (offline-safe)
        try:
            ips = []
            try:
                hostname = socket.gethostname()
                for ip in socket.gethostbyname_ex(hostname)[2]:
                    if not ip.startswith('127.') and not ip.startswith('169.254.'):
                        ips.append(ip)
            except:
                pass
                
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.connect(("8.8.8.8", 80))
                ip = s.getsockname()[0]
                s.close()
                if ip not in ips and not ip.startswith('127.'):
                    ips.insert(0, ip)
            except:
                pass
                
            if ips:
                primary_ip = ips[0]
                parts = primary_ip.split('.')
                start_ip = f"{parts[0]}.{parts[1]}.{parts[2]}.1"
                end_ip = f"{parts[0]}.{parts[1]}.{parts[2]}.254"
                result = {"start_ip": start_ip, "end_ip": end_ip}
                print(f"CCTV Scan Python Backend: Detected local active network range: {start_ip} - {end_ip}")
                return json.dumps(result)
            
            return json.dumps({"start_ip": "192.168.1.1", "end_ip": "192.168.1.254"})
        except Exception as e:
            print(f"CCTV Scan: Error detecting local subnet, defaulting: {e}")
            return json.dumps({"start_ip": "192.168.1.1", "end_ip": "192.168.1.254"})

    def scan_network(self, start_ip, end_ip):
        self.cancel_scan = False
        print(f"CCTV Scan Python Backend: Initiating sweep for range: {start_ip} to {end_ip}")
        
        discovered_devices = []
        local_ips = get_local_ips()
        
        # 1. Trigger SADP Broadcast Discovery across all adapters
        self._update_ui_progress(5, "Broadcast Probes", "Broadcasting Hikvision SADP packets...")
        sadp_results = self._sadp_scan(local_ips)
        discovered_devices.extend(sadp_results)
        
        if self.cancel_scan:
            return json.dumps([])
            
        # 2. Trigger ONVIF Multicast Discovery across all adapters
        self._update_ui_progress(10, "Multicast Probes", "Broadcasting ONVIF WS-Discovery packets...")
        onvif_results = self._onvif_scan(local_ips)
        
        # Merge broadcast results
        for o_dev in onvif_results:
            exists = False
            for s_dev in discovered_devices:
                if s_dev['ipAddress'] == o_dev['ipAddress']:
                    if o_dev['protocol'] not in s_dev['protocol']:
                        s_dev['protocol'] = f"{s_dev['protocol']}/{o_dev['protocol']}"
                    exists = True
                    break
            if not exists:
                discovered_devices.append(o_dev)
 
        if self.cancel_scan:
            return json.dumps([])
 
        # 3. Perform live IP range sweep for active ports
        ips = get_ips_from_range(start_ip, end_ip)
        detected_ips = set(d['ipAddress'] for d in discovered_devices)
        ips_to_scan = [ip for ip in ips if ip not in detected_ips]
        
        total_ips = len(ips_to_scan)
        completed_count = 0
        
        if total_ips > 0:
            print(f"CCTV Scan Python Backend: Performing port sweep on {total_ips} addresses...")
            
            with ThreadPoolExecutor(max_workers=60) as executor:
                futures = {executor.submit(self._check_host_ports, ip): ip for ip in ips_to_scan}
                
                for future in as_completed(futures):
                    if self.cancel_scan:
                        print("CCTV Scan: Aborting socket threads...")
                        break
                        
                    completed_count += 1
                    ip = futures[future]
                    percent = int((completed_count / total_ips) * 85) + 12
                    
                    self._update_ui_progress(percent, ip, f"Scanning IP Address {ip}...")
                    
                    res = future.result()
                    if res:
                        discovered_devices.append(res)
        
        self._update_ui_progress(100, "Scan Complete", "Finished scanning all target range.")
        print(f"CCTV Scan Python Backend: Discovery completed. Discovered {len(discovered_devices)} total physical devices.")
        return json.dumps(discovered_devices)

    def _check_host_ports(self, ip):
        # Scan common CCTV control/stream/web ports
        ports = [80, 554, 8000, 8080, 37777, 34567]
        for port in ports:
            if self.cancel_scan:
                return None
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(0.5)  # Increased timeout from 0.15s to 0.5s for Wi-Fi and offline network reliability
                result = sock.connect_ex((ip, port))
                sock.close()
                if result == 0:
                    dev_type = "IP Camera"
                    if port == 8000:
                        dev_type = "IP Camera (Hikvision)"
                    elif port == 37777:
                        dev_type = "IP Camera (Dahua)"
                    elif port == 34567:
                        dev_type = "IP Camera (NetSurveillance)"
                    
                    gw = get_gateway_for_ip(ip)
                    mac = get_mac_address(ip)
                    return {
                        "id": "port_" + str(uuid.uuid4())[:8],
                        "deviceType": dev_type,
                        "serialNo": f"NET-SCAN-{uuid.uuid4().hex[:12].upper()}",
                        "ipAddress": ip,
                        "port": str(port),
                        "softwareVersion": "Generic Active Host",
                        "gateway": gw,
                        "httpPort": "80",
                        "deviceSerialNo": f"GEN-{ip.replace('.', '-')}",
                        "subnetMask": "255.255.255.0",
                        "macAddress": mac,
                        "dspVersion": "N/A",
                        "bootTime": "N/A",
                        "activated": "Yes",
                        "risk": "Low",
                        "ipv6Address": "",
                        "ipv6Gateway": "",
                        "ipv6Prefix": "",
                        "dhcp": "No",
                        "protocol": "Port Probe",
                        "responseTime": 5,
                        "lastSeen": time.strftime('%Y-%m-%d %H:%M:%S'),
                        "status": "Online"
                    }
            except:
                pass
        return None

    def _update_ui_progress(self, percent, current_ip, log_msg):
        if self.window:
            escaped_ip = current_ip.replace("'", "\\'")
            escaped_log = log_msg.replace("'", "\\'")
            js_code = f"if(window.onScanUpdate) {{ window.onScanUpdate({percent}, '{escaped_ip}', '{escaped_log}'); }}"
            try:
                self.window.evaluate_js(js_code)
            except Exception as e:
                print("JS Eval Error:", e)

    def _sadp_scan(self, local_ips):
        devices = []
        payload = '<?xml version="1.0" encoding="utf-8"?><Query><Types>Device</Types></Query>'.encode('utf-8')
        
        for ip in local_ips:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.bind((ip, 0))
                sock.settimeout(0.6)
                sock.sendto(payload, ('255.255.255.255', 37020))
                
                start_time = time.time()
                while time.time() - start_time < 0.6:
                    ready = select.select([sock], [], [], 0.1)
                    if ready[0]:
                        data, addr = sock.recvfrom(4096)
                        try:
                            raw_data = data.decode('utf-8', errors='ignore')
                            dev_info = self._parse_sadp_response(raw_data, addr[0])
                            if dev_info:
                                if not any(d['ipAddress'] == dev_info['ipAddress'] for d in devices):
                                    devices.append(dev_info)
                        except Exception as e:
                            print(f"Error parsing SADP response from {addr[0]}: {e}")
                sock.close()
            except Exception as e:
                print(f"SADP scan failure on adapter {ip}: {e}")
                
        return devices

    def _parse_sadp_response(self, xml_str, fallback_ip):
        cleaned_xml = re.sub(r'\sxmlns="[^"]+"', '', xml_str, count=1)
        root = ET.fromstring(cleaned_xml)
        
        def get_node_text(tag):
            node = root.find(tag)
            return node.text if node is not None else ''

        raw_mac = get_node_text('MACVal') or get_node_text('MAC') or get_node_text('Mac') or ''
        raw_mac = re.sub(r'[^0-9a-fA-F]', '', raw_mac)
        if len(raw_mac) == 12:
            mac_addr = ':'.join(raw_mac[i:i+2].upper() for i in range(0, 12, 2))
        else:
            mac_addr = get_mac_address(fallback_ip)
        
        is_active_val = get_node_text('DeviceActiveVal')
        is_activated = 'Yes' if is_active_val in ['1', 'true'] else 'No'
        risk_level = 'None' if is_activated == 'Yes' else 'High'
        dev_model = get_node_text('DeviceType') or 'Generic Hikvision'
        
        return {
            "id": "sadp_" + str(uuid.uuid4())[:8],
            "deviceType": "IP Camera (Hikvision)",
            "deviceModel": dev_model,
            "serialNo": get_node_text('DeviceSerialVal') or get_node_text('SerialNo') or 'N/A',
            "ipAddress": get_node_text('IPv4Address') or fallback_ip,
            "port": get_node_text('CommandPort') or '8000',
            "softwareVersion": get_node_text('SoftwareVersion') or 'N/A',
            "gateway": get_node_text('IPv4Gateway') or 'N/A',
            "httpPort": get_node_text('HttpPort') or '80',
            "deviceSerialNo": get_node_text('DeviceSerialVal') or 'N/A',
            "subnetMask": get_node_text('IPv4SubnetMask') or '255.255.255.0',
            "macAddress": mac_addr,
            "dspVersion": get_node_text('DSPVersion') or 'N/A',
            "bootTime": get_node_text('BootTime') or 'N/A',
            "activated": is_activated,
            "risk": risk_level,
            "ipv6Address": get_node_text('IPv6Address') or '',
            "ipv6Gateway": get_node_text('IPv6Gateway') or '',
            "ipv6Prefix": get_node_text('IPv6Prefix') or '',
            "dhcp": 'Yes' if get_node_text('DHCP') in ['1', 'true'] else 'No',
            "protocol": 'SADP',
            "responseTime": 6,
            "lastSeen": time.strftime('%Y-%m-%d %H:%M:%S'),
            "status": "Online"
        }

    def _onvif_scan(self, local_ips):
        devices = []
        msg_id = f"uuid:{uuid.uuid4()}"
        soap_envelope = f'''<?xml version="1.0" encoding="utf-8"?>
        <Envelope xmlns="http://www.w3.org/2003/05/soap-envelope" xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
            <Header>
                <MessageID>{msg_id}</MessageID>
                <To>urn:schemas-xmlsoap-org:device:targets</To>
                <Action>http://schemas.xmlsoap-org.xmlsoap.org/ws/2005/04/discovery/Probe</Action>
            </Header>
            <Body>
                <Probe>
                    <Types>dn:NetworkVideoTransmitter</Types>
                </Probe>
            </Body>
        </Envelope>'''.encode('utf-8')

        for ip in local_ips:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
                sock.bind((ip, 0))
                sock.settimeout(0.6)
                sock.sendto(soap_envelope, ('239.255.255.250', 3702))
                
                start_time = time.time()
                while time.time() - start_time < 0.6:
                    ready = select.select([sock], [], [], 0.1)
                    if ready[0]:
                        data, addr = sock.recvfrom(4096)
                        resp_str = data.decode('utf-8', errors='ignore')
                        
                        dev_ip = addr[0]
                        port = '80'
                        
                        xaddrs_match = re.search(r'<[^:>]*:XAddrs>([^<]+)</[^:>]*:XAddrs>', resp_str)
                        if xaddrs_match:
                            xaddrs = xaddrs_match.group(1).split()
                            for xaddr in xaddrs:
                                ip_port_match = re.search(r'https?://([^:/]+)(?::(\d+))?', xaddr)
                                if ip_port_match:
                                    dev_ip = ip_port_match.group(1)
                                    if ip_port_match.group(2):
                                        port = ip_port_match.group(2)
                                    break
                        
                        if not any(d['ipAddress'] == dev_ip for d in devices):
                            gw = get_gateway_for_ip(dev_ip)
                            mac = get_mac_address(dev_ip)
                            
                            # Parse ONVIF scopes for model and manufacturer
                            scopes_match = re.search(r'<([^:>]*:)?Scopes>([^<]+)</\1?Scopes>', resp_str)
                            model = "ONVIF Camera"
                            manufacturer = "Generic"
                            if scopes_match:
                                import urllib.parse
                                scopes_list = scopes_match.group(2).split()
                                for scope in scopes_list:
                                    scope_decoded = urllib.parse.unquote(scope)
                                    name_match = re.search(r'/name/([^/\s]+)', scope_decoded, re.IGNORECASE)
                                    if name_match:
                                        val = name_match.group(1).replace('_', ' ').strip()
                                        if val:
                                            manufacturer = val
                                    hw_match = re.search(r'/hardware/([^/\s]+)', scope_decoded, re.IGNORECASE)
                                    if hw_match:
                                        val = hw_match.group(1).replace('_', ' ').strip()
                                        if val:
                                            model = val
                            
                            devices.append({
                                "id": "onvif_" + str(uuid.uuid4())[:8],
                                "deviceType": f"IP Camera ({manufacturer})",
                                "deviceModel": model,
                                "serialNo": f"ONVIF-{uuid.uuid4().hex[:12].upper()}",
                                "ipAddress": dev_ip,
                                "port": "80",
                                "softwareVersion": "ONVIF Discovery Profile",
                                "gateway": gw,
                                "httpPort": port,
                                "deviceSerialNo": "ONVIF-Device",
                                "subnetMask": "255.255.255.0",
                                "macAddress": mac,
                                "dspVersion": "N/A",
                                "bootTime": "N/A",
                                "activated": "Yes",
                                "risk": "Low",
                                "ipv6Address": "",
                                "ipv6Gateway": "",
                                "ipv6Prefix": "",
                                "dhcp": "Yes",
                                "protocol": "ONVIF",
                                "responseTime": 10,
                                "lastSeen": time.strftime('%Y-%m-%d %H:%M:%S'),
                                "status": "Online"
                            })
                sock.close()
            except Exception as e:
                print(f"ONVIF scan failure on adapter {ip}: {e}")
                
        return devices

def main():
    if getattr(sys, 'frozen', False):
        current_dir = sys._MEIPASS
    else:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        
    html_path = os.path.join(current_dir, 'index.html')
    
    if not os.path.exists(html_path):
        html_path = os.path.join(os.getcwd(), 'index.html')
        
    if not os.path.exists(html_path):
        print("Error: index.html not found.")
        return
        
    url = f"file:///{html_path.replace(os.sep, '/')}"
    
    api = ScannerAPI()
    
    window = webview.create_window(
        title='CCTV Scan - Network Camera Security Audit Console',
        url=url,
        width=1366,
        height=820,
        resizable=True,
        min_size=(1024, 768),
        js_api=api
    )
    
    api.set_window(window)
    
    webview.start()

if __name__ == '__main__':
    main()
