# -*- coding: utf-8 -*-
################################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>).
#    Author: Cybrosys Techno Solutions (odoo@cybrosys.com)
#
#    You can modify it under the terms of the GNU AFFERO
#    GENERAL PUBLIC LICENSE (AGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU AFFERO GENERAL PUBLIC LICENSE (AGPL v3) for more details.
#
#    You should have received a copy of the GNU AFFERO GENERAL PUBLIC LICENSE
#    (AGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
################################################################################
import json
import logging
import time as time_module
from collections import defaultdict
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, date, time as dt_time
import pytz
import requests
from requests.auth import HTTPDigestAuth
from odoo import _, api, exceptions, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class HikvisionDevice(models.Model):
    """Model for managing Hikvision biometric devices."""

    _name = 'hikvision.device'
    _inherit = ['mail.thread']
    _description = 'Hikvision Biometric Device'

    name = fields.Char(help='Name of the Biometric Device', required=True)
    ip_address = fields.Char("Device IP", help='The IP address of the Device', required=True)
    username = fields.Char("Username", help="Username of the device", required=True)
    password = fields.Char("Password", help="Password of the device", required=True)
    image = fields.Image()
    device_name = fields.Char("Device Name", help='Name of the Device')
    device_id = fields.Char("Device Id", help="Id of the the device")
    device_model = fields.Char("Model", help="Model of the device")
    device_serial_no = fields.Char("Serial No", help="Serial No of the device")
    device_mac_address = fields.Char(string='Device Mac ID', help='Mac ID of the Device')

    def _get_api_config(self, endpoint=""):
        """Get API configuration for device requests."""
        url = f"http://{self.ip_address}{endpoint}"
        auth = HTTPDigestAuth(self.username, self.password)
        headers = {"Content-Type": "application/json"}
        return url, auth, headers

    def test_connection(self):
        """Test connection and fetch device details."""
        for device in self:
            url = f"http://{device.ip_address}/ISAPI/System/deviceInfo"
            try:
                response = requests.get(url, auth=HTTPDigestAuth(device.username, device.password))
                if response.status_code == 200:
                    root = ET.fromstring(response.content)
                    ns_uri = root.tag[root.tag.find("{") + 1:root.tag.find("}")]
                    ns = {'ns': ns_uri}
                    device.device_name = root.findtext('ns:deviceName', namespaces=ns)
                    device.device_id = root.findtext('ns:deviceID', namespaces=ns)
                    device.device_model = root.findtext('ns:model', namespaces=ns)
                    device.device_serial_no = root.findtext('ns:serialNumber', namespaces=ns)
                    device.device_mac_address = root.findtext('ns:macAddress', namespaces=ns)
                    return {
                        'type': 'ir.actions.client',
                        'tag': 'display_notification',
                        'params': {
                            'message': _('Successfully Connected'),
                            'type': 'success',
                            'sticky': False
                        }
                    }
            except Exception as error:
                raise ValidationError(f'{error}')

    def fetch_attendance(self, start_date=None, end_date=None):
        """Fetch attendance events within date range."""
        if not self.ip_address:
            raise exceptions.UserError(_("Device IP address is not configured."))
        if not self.username or not self.password:
            raise exceptions.UserError(_("Device credentials are not configured."))

        user_tz = self.env.user.tz or "UTC"
        local_tz = pytz.timezone(user_tz)

        if not start_date or not end_date:
            today = datetime.now(local_tz).date()
            start_date = today
            end_date = today

        start_datetime = local_tz.localize(datetime.combine(start_date, dt_time.min))
        end_datetime = local_tz.localize(datetime.combine(end_date, dt_time.max))

        start_utc = start_datetime.astimezone(pytz.UTC)
        end_utc = end_datetime.astimezone(pytz.UTC)

        url, auth, headers = self._get_api_config("/ISAPI/AccessControl/AcsEvent?format=json")

        payload_template = {
            "AcsEventCond": {
                "searchID": "1",
                "searchResultPosition": 0,
                "maxResults": 30,
                "major": 5,
                "minor": 0,
                "startTime": start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "endTime": end_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            }
        }

        all_events = []
        position = 0
        total_matches = None

        while True:
            payload_template["AcsEventCond"]["searchResultPosition"] = position
            try:
                # The device rejects a reused digest nonce (401), so authenticate every page
                response = requests.post(url, auth=HTTPDigestAuth(self.username, self.password), json=payload_template, headers=headers, timeout=10)
                response.raise_for_status()
                try:
                    data = response.json()
                except json.JSONDecodeError:
                    raise exceptions.UserError(_("Invalid JSON response from device: %s", response.text))

                events = data.get('AcsEvent', {}).get('InfoList', [])
                if total_matches is None:
                    total_matches = data.get('AcsEvent', {}).get('totalMatches', 0)

                if not events:
                    break

                all_events.extend(events)

                if len(events) < payload_template["AcsEventCond"]["maxResults"]:
                    break

                position += payload_template["AcsEventCond"]["maxResults"]

                if total_matches and len(all_events) >= total_matches:
                    break

            except requests.exceptions.ConnectionError as e:
                raise exceptions.UserError(_("Failed to connect to the device at %(ip)s: %(error)s", ip=self.ip_address, error=e))
            except requests.exceptions.HTTPError as e:
                raise exceptions.UserError(_("HTTP error occurred: %s", e))
            except requests.exceptions.RequestException as e:
                raise exceptions.UserError(_("Error communicating with the device: %s", e))

        return all_events

    def fetch_all_attendance(self, start_date=None, end_date=None):
        """Fetch the attendance events between two dates (local days).

        Without dates it fetches the last two years.
        """
        if not self.ip_address:
            raise exceptions.UserError(_("Device IP address is not configured."))
        if not self.username or not self.password:
            raise exceptions.UserError(_("Device credentials are not configured."))

        if start_date and end_date:
            local_tz = pytz.timezone(self.env.user.tz or "UTC")
            start_date = local_tz.localize(datetime.combine(start_date, dt_time.min)).astimezone(pytz.UTC)
            end_date = local_tz.localize(datetime.combine(end_date, dt_time.max)).astimezone(pytz.UTC)
        else:
            now = datetime.now(pytz.UTC)
            start_date = now - timedelta(days=730)
            end_date = now + timedelta(days=30)

        all_events = []
        current_date = start_date

        job = self.env.context.get('job')
        total_chunks = 0
        tmp = start_date
        while tmp < end_date:
            total_chunks += 1
            tmp = min(tmp + timedelta(days=3), end_date)
        processed_chunks = 0

        while current_date < end_date:
            chunk_end = min(current_date + timedelta(days=3), end_date)

            # A failing chunk is retried a few times and then skipped, so the
            # job never keeps asking the device for the same days forever.
            for attempt in range(3):
                try:
                    all_events.extend(self._fetch_attendance_chunk(current_date, chunk_end))
                    break
                except Exception as error:
                    _logger.warning("Hikvision %s: could not download %s - %s (attempt %s): %s",
                                    self.name, current_date, chunk_end, attempt + 1, error)
                    time_module.sleep(2)
            processed_chunks += 1

            if job:
                try:
                    if hasattr(job, 'set_progress'):
                        job.set_progress(processed_chunks, total=total_chunks)
                    elif hasattr(job, 'progress'):
                        job.progress = min(100, int(processed_chunks * 100 / total_chunks))
                except Exception:
                    pass

            time_module.sleep(0.5)
            current_date = chunk_end

        return all_events

    def _fetch_attendance_chunk(self, start_date, end_date):
        """Fetch attendance for a date range chunk."""
        url, auth, headers = self._get_api_config("/ISAPI/AccessControl/AcsEvent?format=json")

        payload_template = {
            "AcsEventCond": {
                "searchID": "1",
                "searchResultPosition": 0,
                "maxResults": 30,
                "major": 5,
                "minor": 0,
                "startTime": start_date.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "endTime": end_date.strftime("%Y-%m-%dT%H:%M:%SZ")
            }
        }

        chunk_events = []
        position = 0
        total_matches = None

        while True:
            payload_template["AcsEventCond"]["searchResultPosition"] = position
            try:
                # The device rejects a reused digest nonce (401), so authenticate every page
                response = requests.post(url, auth=HTTPDigestAuth(self.username, self.password), json=payload_template, headers=headers, timeout=30)
                try:
                    response.raise_for_status()
                except requests.exceptions.HTTPError as e:
                    if response.status_code == 401:
                        try:
                            test_url, test_auth, _headers = self._get_api_config("/ISAPI/System/deviceInfo")
                            requests.get(test_url, auth=test_auth, timeout=10)
                        except Exception:
                            pass
                        response = requests.post(url, auth=HTTPDigestAuth(self.username, self.password), json=payload_template, headers=headers, timeout=30)
                        response.raise_for_status()
                    else:
                        raise
                try:
                    data = response.json()
                except json.JSONDecodeError:
                    raise exceptions.UserError(_("Invalid JSON response from device: %s", response.text))

                events = data.get('AcsEvent', {}).get('InfoList', [])
                if total_matches is None:
                    total_matches = data.get('AcsEvent', {}).get('totalMatches', 0)

                if not events:
                    break

                chunk_events.extend(events)

                # The device may return fewer results than asked for; it says
                # "MORE" while there are still events to read.
                status = data.get('AcsEvent', {}).get('responseStatusStrg')
                if status:
                    if status != "MORE":
                        break
                elif len(events) < payload_template["AcsEventCond"]["maxResults"]:
                    break

                position += len(events)

                if total_matches and len(chunk_events) >= total_matches:
                    break

            except requests.exceptions.ConnectionError as e:
                raise exceptions.UserError(_("Failed to connect to the device at %(ip)s: %(error)s", ip=self.ip_address, error=e))
            except requests.exceptions.HTTPError as e:
                raise exceptions.UserError(_("HTTP error occurred: %s", e))
            except requests.exceptions.Timeout as e:
                raise exceptions.UserError(_("Request timed out: %s", e))
            except requests.exceptions.RequestException as e:
                raise exceptions.UserError(_("Error communicating with the device: %s", e))

        return chunk_events

    def fetch_and_create_attendance(self, start_date=None, end_date=None):
        """Queue job to download and create attendance records."""
        self.ensure_one()

        self.with_delay(
            description=f"Download Attendance from {self.name} ({self.ip_address})",
            priority=5,
            max_retries=3,
        ).job_download_attendance(self.id, start_date=start_date, end_date=end_date)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Job Queued'),
                'message': _(
                    'Attendance download job has been queued. You can monitor its progress in the Job Queue menu.'),
                'type': 'info',
                'sticky': False
            }
        }

    def download_all_attendance(self):
        """Ask for the date range to download."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Descargar marcaciones'),
            'res_model': 'hikvision.attendance.download',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_device_id': self.id},
        }

    def _queue_download_range(self, start_date, end_date):
        """Queue the job that downloads the attendance between two dates."""
        self.ensure_one()
        self.with_delay(
            description=f"Download Attendance {start_date} - {end_date} from {self.name} ({self.ip_address})",
            priority=5,
            max_retries=3,
        ).job_download_all_attendance(self.id, start_date=start_date, end_date=end_date)

    def action_clean_attendance(self):
        """Open the screen to delete the attendances of a date range."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Limpiar marcaciones'),
            'res_model': 'hikvision.attendance.clean',
            'view_mode': 'form',
            'target': 'new',
        }

    def job_download_attendance(self, device_id, start_date=None, end_date=None):
        """Job to download and create attendance records."""
        device = self.env['hikvision.device'].browse(device_id)
        if not device.exists():
            raise exceptions.UserError(_("Device with ID %s not found", device_id))

        try:
            events = device.fetch_attendance(start_date=start_date, end_date=end_date)

            created_count, updated_count, skipped_count = device._process_attendance_events(events)

            return f"Attendance download completed successfully. Processed {len(events)} events, Created {created_count} records, Updated {updated_count} records, Skipped {skipped_count} events"

        except Exception as e:
            raise e

    def _process_attendance_events(self, events):
        """Build one attendance per employee and day from the device events.

        The device does not report whether a punch is a check-in or a
        check-out (the door must be punched to open), so the first punch of
        the day is the check-in and the last one is the check-out.
        A day with a single punch stays open only while the day is not over;
        then it is closed at the end of the day (23:59:59). A real check-out
        downloaded later replaces that automatic one.
        Returns (created, updated, skipped).
        """
        employees = {}
        punches = defaultdict(list)
        skipped_count = 0

        for event in events:
            emp_no = event.get("employeeNoString")
            pass_time_str = event.get("time")
            if not emp_no or not pass_time_str:
                continue

            if emp_no not in employees:
                employees[emp_no] = self.env["hr.employee"].search(
                    [("hikvision_number", "=", emp_no)], limit=1
                )
            employee = employees[emp_no]
            if not employee:
                skipped_count += 1
                continue

            try:
                pass_time = datetime.strptime(pass_time_str, "%Y-%m-%dT%H:%M:%S%z")
            except ValueError:
                skipped_count += 1
                continue
            pass_time_utc = pass_time.astimezone(pytz.UTC).replace(tzinfo=None)
            # Biggest: se toman también las marcaciones anteriores a la creación del empleado en Odoo
            # (se vinculan después de empezar a marcar); el rango de la descarga limita las fechas.

            local_tz = pytz.timezone(employee.tz or self.env.user.tz or "UTC")
            punches[(employee, pass_time.astimezone(local_tz).date())].append(pass_time_utc)

        created_count, updated_count, apply_skipped = self._apply_punches(punches)
        return created_count, updated_count, skipped_count + apply_skipped

    @api.model
    def _apply_punches(self, punches):
        """Merge punches into the attendances, one attendance per employee and day.

        ``punches`` is {(employee, local day): [UTC naive datetimes]}. The first
        punch of the day is the check-in and the last one the check-out; see
        _process_attendance_events. Returns (created, updated, skipped).
        """
        Attendance = self.env["hr.attendance"].sudo()
        created_count = 0
        updated_count = 0
        skipped_count = 0

        for (employee, day), times in sorted(punches.items(), key=lambda item: item[0][1]):
            local_tz = pytz.timezone(employee.tz or self.env.user.tz or "UTC")
            day_start = local_tz.localize(datetime.combine(day, dt_time.min)).astimezone(pytz.UTC).replace(tzinfo=None)
            day_end = local_tz.localize(datetime.combine(day, dt_time.max)).astimezone(pytz.UTC).replace(tzinfo=None)
            day_close = self._get_day_close(employee, day_start)

            try:
                with self.env.cr.savepoint():
                    previous_open = Attendance.search([
                        ("employee_id", "=", employee.id),
                        ("check_out", "=", False),
                        ("check_in", "<", day_start),
                    ])
                    for attendance in previous_open:
                        attendance.write({"check_out": self._get_day_close(employee, attendance.check_in)})
                        updated_count += 1

                    attendance = Attendance.search([
                        ("employee_id", "=", employee.id),
                        ("check_in", ">=", day_start),
                        ("check_in", "<=", day_end),
                        ("adjustment_approval_id", "=", False),
                    ], order="check_in", limit=1)
                    if attendance:
                        # A check-out on a later day, or the automatic one at the
                        # end of the day, is not kept: the attendance is rebuilt
                        # with the punches of its own day.
                        times = times + [attendance.check_in]
                        if attendance.check_out and attendance.check_out < day_close:
                            times.append(attendance.check_out)

                    check_in = min(times)
                    check_out = max(times) if max(times) > check_in else False
                    if not check_out and (day < datetime.now(local_tz).date() or Attendance.search_count([
                        ("employee_id", "=", employee.id),
                        ("check_in", ">", day_end),
                    ], limit=1)):
                        check_out = day_close

                    if not attendance:
                        Attendance.create({
                            "employee_id": employee.id,
                            "check_in": check_in,
                            "check_out": check_out,
                        })
                        created_count += 1
                    elif attendance.check_in != check_in or attendance.check_out != check_out:
                        attendance.write({"check_in": check_in, "check_out": check_out})
                        updated_count += 1
            except (UserError, ValidationError):
                # e.g. the attendance is linked to a validated work entry
                skipped_count += 1

        return created_count, updated_count, skipped_count

    def job_download_all_attendance(self, device_id, start_date=None, end_date=None):
        """Job to download the attendance records of a date range (all without dates)."""
        device = self.env['hikvision.device'].browse(device_id)
        if not device.exists():
            raise exceptions.UserError(_("Device with ID %s not found", device_id))

        try:
            device.test_connection()
            events = device.fetch_all_attendance(start_date=start_date, end_date=end_date)
            self.env.cr.commit()

            created_count, updated_count, skipped_count = device._process_attendance_events(events)

            return f"All attendance download completed successfully. Processed {len(events)} events, Created {created_count} records, Updated {updated_count} records, Skipped {skipped_count} events"

        except Exception as e:
            try:
                self.env.cr.rollback()
            except:
                pass
            raise e

    def fetch_employees(self):
        """Open the screen to link the device users with the Odoo employees."""
        self.ensure_one()
        return self.env['hikvision.employee.sync']._open_for_device(self)

    def _get_device_users(self):
        """Return every user of the device as {'number', 'name'}, page by page."""
        self.ensure_one()
        url, auth, headers = self._get_api_config("/ISAPI/AccessControl/UserInfo/Search?format=json")
        users = []
        position = 0
        for _page in range(200):
            payload = {
                "UserInfoSearchCond": {
                    "searchID": "1",
                    "searchResultPosition": position,
                    "maxResults": 30
                }
            }
            try:
                response = requests.post(url, auth=auth, json=payload, headers=headers, timeout=10)
            except requests.exceptions.RequestException as error:
                raise UserError(_("No se pudo conectar con el dispositivo %(device)s: %(error)s",
                                  device=self.name, error=error))
            if response.status_code != 200:
                raise UserError(_("El dispositivo %(device)s no devolvió los usuarios: %(error)s",
                                  device=self.name, error=response.text))
            result = response.json().get("UserInfoSearch", {})
            page = result.get("UserInfo", [])
            for user in page:
                number = (user.get("employeeNo") or "").strip()
                if number:
                    users.append({"number": number, "name": (user.get("name") or "").strip()})
            position += len(page)
            if not page or result.get("responseStatusStrg") != "MORE":
                break
        return users

    def fetch_logs(self):
        """Fetch and store attendance logs."""
        events = self.fetch_attendance()

        minor_to_attendance_type = {
            38: '1',
            75: '15',
            181: '3',
        }
        status_to_punch_type = {
            'checkIn': '0',
            'checkOut': '1',
            'breakOut': '2',
            'breakIn': '3',
            'overtimeIn': '4',
            'overtimeOut': '5',
            'duplicate': '255',
        }

        for event in events:
            emp_no = event.get("employeeNoString")
            if not emp_no:
                continue

            emp = self.env['hr.employee'].search([('hikvision_number', '=', emp_no)], limit=1)
            if not emp:
                continue

            punch_time_str = event.get("time")
            if not punch_time_str:
                continue
            try:
                normalized = punch_time_str.replace('Z', '+00:00')
                punch_dt = datetime.fromisoformat(normalized)
                punch_dt = punch_dt.astimezone(pytz.UTC).replace(tzinfo=None)

            except Exception:
                try:
                    punch_dt = datetime.strptime(punch_time_str[:19], '%Y-%m-%dT%H:%M:%S')
                except Exception:
                    continue

            minor_raw = event.get("minor")
            try:
                minor_val = int(minor_raw) if minor_raw is not None else None
            except (ValueError, TypeError):
                minor_val = None

            attendance_type = minor_to_attendance_type.get(minor_val, '255')
            punch_type = status_to_punch_type.get(event.get("attendanceStatus"), '255')

            existing_log = self.env['hikvision.logs'].search([
                ('employee_id', '=', emp.id),
                ('punching_time', '=', punch_dt),
                ('punch_type', '=', punch_type),
                ('attendance_type', '=', attendance_type),
            ], limit=1)

            if not existing_log:
                self.env['hikvision.logs'].sudo().create({
                    'date': punch_dt.date(),
                    'employee_id': emp.id,
                    'punch_type': punch_type,
                    'attendance_type': attendance_type,
                    'punching_time': punch_dt,
                })

    def set_time(self):
        """Set device time to system time."""
        now = datetime.now()
        offset_minutes = -int((datetime.utcnow() - now).total_seconds() / 60)
        sign = "+" if offset_minutes >= 0 else "-"
        tz_hours = str(abs(offset_minutes) // 60).zfill(2)
        tz_minutes = str(abs(offset_minutes) % 60).zfill(2)

        local_time_str = now.strftime(f"%Y-%m-%dT%H:%M:%S{sign}{tz_hours}:{tz_minutes}")

        xml_payload = f"""<?xml version="1.0" encoding="UTF-8"?>
    <Time xmlns="http://www.hikvision.com/ver10/XMLSchema">
        <timeMode>manual</timeMode>
        <localTime>{local_time_str}</localTime>
    </Time>
    """

        url = f"http://{self.ip_address}/ISAPI/System/time"
        auth = HTTPDigestAuth(self.username, self.password)

        response = requests.put(
            url,
            auth=auth,
            headers={"Content-Type": "application/xml"},
            data=xml_payload
        )

        if response.status_code == 200:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'message': _('Successfully Set the Time'),
                    'type': 'success',
                    'sticky': False
                }
            }
        else:
            raise UserError(_("Please Check the Connection"))

    def _get_next_hikvision_employee_no(self):
        """Get next available employee number."""
        url, auth, headers = self._get_api_config("/ISAPI/AccessControl/UserInfo/Search?format=json")

        payload = {
            "UserInfoSearchCond": {
                "searchID": "1",
                "maxResults": 1000,
                "searchResultPosition": 0
            }
        }

        used_numbers = set()
        try:
            resp = requests.post(url, auth=auth, json=payload, headers=headers, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                user_list = data.get("UserInfoSearch", {}).get("UserInfo", [])
                for user in user_list:
                    try:
                        num = int(user.get("employeeNo"))
                        used_numbers.add(num)
                    except (ValueError, TypeError):
                        continue
        except Exception:
            pass

        all_odoo_employees = self.env["hr.employee"].with_context(active_test=False).search([
            ("hikvision_number", "!=", False)
        ])

        for emp in all_odoo_employees:
            try:
                num = int(emp.hikvision_number)
                used_numbers.add(num)
            except (ValueError, TypeError):
                continue

        if used_numbers:
            max_no = max(used_numbers)
            next_no = max_no + 1
        else:
            next_no = 1

        return next_no

    def create_hikvision_user(self, employee):
        """Create user on Hikvision device."""
        new_employee_no = self._get_next_hikvision_employee_no()

        employee.hikvision_number = new_employee_no
        self.env.cr.commit()

        url, auth, headers = self._get_api_config("/ISAPI/AccessControl/UserInfo/Record?format=json")

        payload = {
            "UserInfo": {
                "employeeNo": str(new_employee_no),
                "name": employee.name,
                "userType": "normal",
                "valid": {
                    "enable": True,
                    "beginTime": "2020-01-01T00:00:00",
                    "endTime": "2030-01-01T23:59:59"
                },
                "doorRight": "1",
                "RightPlan": [{
                    "doorNo": 1,
                    "planTemplateNo": "1"
                }],
                "faceURL": ""
            }
        }

        response = requests.post(url, auth=auth, json=payload, headers=headers, timeout=10)
        if response.status_code in (200, 201):
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'message': _('User created successfully on Hikvision device with ID: %s') % new_employee_no,
                    'type': 'success',
                    'sticky': False
                }
            }
        else:
            employee.hikvision_number = False
            self.env.cr.commit()
            raise UserError(_("Failed to create user: %s") % response.text)

    def update_hikvision_user(self, employee):
        """Update user on Hikvision device."""
        if not employee.hikvision_number:
            raise UserError(_("This employee does not have a Hikvision number."))

        url, auth, headers = self._get_api_config("/ISAPI/AccessControl/UserInfo/Modify?format=json")

        payload = {
            "UserInfo": {
                "employeeNo": employee.hikvision_number,
                "name": employee.name,
                "userType": "normal",
                "valid": {
                    "enable": True,
                    "beginTime": "2020-01-01T00:00:00",
                    "endTime": "2030-01-01T23:59:59"
                },
                "doorRight": "1",
                "RightPlan": [{
                    "doorNo": 1,
                    "planTemplateNo": "1"
                }],
                "faceURL": ""
            }
        }

        response = requests.put(url, auth=auth, json=payload, headers=headers, timeout=10)
        if response.status_code in (200, 201):
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'message': _('User updated successfully on Hikvision device.'),
                    'type': 'success',
                    'sticky': False
                }
            }
        else:
            raise UserError(_("Failed to update user: %s") % response.text)

    def archive_hikvision_user(self, employee):
        """Delete user from Hikvision device when archived."""
        if not employee.hikvision_number:
            raise UserError(_("This employee does not have a Hikvision number."))

        url, auth, headers = self._get_api_config("/ISAPI/AccessControl/UserInfo/Delete?format=json")

        payload = {
            "UserInfoDelCond": {
                "EmployeeNoList": [
                    {
                        "employeeNo": employee.hikvision_number
                    }
                ]
            }
        }

        try:
            response = requests.put(url, auth=auth, json=payload, headers=headers, timeout=10)
        except requests.RequestException as e:
            raise UserError(_("Connection error: %s") % e)

        if response.status_code in (200, 201):
            employee.active = False
            self.env.cr.commit()
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'message': _(
                        'User deleted from device successfully. ID %s preserved in Odoo.') % employee.hikvision_number,
                    'type': 'success',
                    'sticky': False
                }
            }
        else:
            raise UserError(_("Failed to delete user from device: %s") % response.text)

    def delete_hikvision_user(self, employee):
        """Delete user from Hikvision device."""
        return self.archive_hikvision_user(employee)

    @api.model
    def _get_day_close(self, employee, check_in):
        """End of the local day (23:59:59, in UTC) of a check-in.

        An attendance without check-out is closed there once its day is over.
        """
        local_tz = pytz.timezone(employee.tz or self.env.user.tz or "UTC")
        day = pytz.UTC.localize(check_in).astimezone(local_tz).date()
        return local_tz.localize(datetime.combine(day, dt_time(23, 59, 59))).astimezone(pytz.UTC).replace(tzinfo=None)

    @api.model
    def _get_auto_close_employee_domain(self):
        """Attendances whose open days are closed automatically (hr.attendance domain)."""
        return [("employee_id.hikvision_number", "!=", False)]

    @api.model
    def _close_finished_open_attendances(self):
        """Close at the end of their day the attendances left open on a day that is over.

        Only for employees linked to Hikvision: someone who punched once and
        never again must not look checked in for days.
        """
        attendances = self.env["hr.attendance"].sudo().search(
            [("check_out", "=", False), ("adjustment_approval_id", "=", False)]
            + self._get_auto_close_employee_domain()
        )
        closed = 0
        for attendance in attendances:
            local_tz = pytz.timezone(attendance.employee_id.tz or self.env.user.tz or "UTC")
            check_in_day = pytz.UTC.localize(attendance.check_in).astimezone(local_tz).date()
            if check_in_day >= datetime.now(local_tz).date():
                continue
            try:
                with self.env.cr.savepoint():
                    attendance.write({"check_out": self._get_day_close(attendance.employee_id, attendance.check_in)})
                    closed += 1
            except (UserError, ValidationError):
                continue
        return closed

    @api.model
    def cron_download_attendance_all_devices(self):
        """Cron job to download yesterday's and today's attendance from all devices.

        It runs several times a day so the check-out keeps moving to the
        last punch of the day. Yesterday is included to catch the punches
        made after the last run of the night.
        """
        self._close_finished_open_attendances()
        devices = self.search([])
        today = fields.Date.context_today(self)

        success_count = 0
        error_count = 0

        for device in devices:
            try:
                device.fetch_and_create_attendance(start_date=today - timedelta(days=1), end_date=today)
                success_count += 1
                time_module.sleep(2)
            except Exception:
                error_count += 1
                continue

        return True
