"""
Tally Client Wrapper for Frappe/ERPNext Integration

This module provides a Frappe-friendly wrapper around the TallyClient,
handling connection management, error handling, and data transformation.
"""

import frappe
from frappe import _
from tally_erpnext.tally.xmlFunctions import TallyClient as BaseTallyClient


class TallyClient:
	"""
	Wrapper class for TallyClient that integrates with Frappe's settings and error handling.
	"""

	def __init__(self, customer, host=None, port=None, timeout=30):
		"""
		Initialize Tally Client for one client (Customer). tally_erpnext is a
		central connector shared by every client - each Customer has its own
		Tally Settings row (own TallyBridge agent/API key, since each client's
		Tally runs on their own PC) - see apps/tally_erpnext/TALLYBRIDGE.md.
		There is deliberately no default customer: silently falling back to
		one client's settings would risk pushing another client's data to the
		wrong Tally.

		Args:
			customer: Customer (client) this request is for - required
			host: Tally server host (direct mode only; defaults to settings or localhost)
			port: Tally server port (direct mode only; defaults to settings or 9000)
			timeout: Request timeout in seconds (defaults to 30)
		"""
		if not customer:
			frappe.throw(_("TallyClient requires a Customer - tally_erpnext holds one Tally Settings row per client."))

		self.customer = customer
		settings = self.get_tally_settings(customer)
		self.default_company = settings.get("default_company")
		relay_kwargs = {}

		if settings.get("connection_mode", "Relay (TallyBridge)") == "Relay (TallyBridge)":
			if not (settings.get("agent_id") and settings.get("api_key")):
				frappe.throw(_("Tally Settings: Agent ID and API Key are required for Relay (TallyBridge) mode."))
			relay_kwargs = {
				"relay_base_url": settings.get("relay_base_url"),
				"agent_id": settings.get("agent_id"),
				"api_key": settings.get("api_key"),
			}
			host = host or "http://localhost"
			port = port or 9000
		else:
			host = host or settings.get("host", "localhost")
			port = port or settings.get("port", 9000)

		# Format host as URL if not already
		if not host.startswith("http"):
			tally_url = f"http://{host}"
		else:
			tally_url = host

		try:
			self.client = BaseTallyClient(
				tally_url=tally_url, tally_port=int(port), timeout=timeout, **relay_kwargs
			)
		except Exception as e:
			frappe.throw(_("Failed to initialize Tally Client: {0}").format(str(e)))

	@staticmethod
	def get_tally_settings(customer):
		"""
		Get this Customer's Tally Settings row

		Args:
			customer: Customer (client) name

		Returns:
			dict: Tally settings for this customer
		"""
		if not frappe.db.exists("Tally Settings", customer):
			frappe.throw(_("No Tally Settings found for Customer {0} - create one first.").format(customer))

		settings = frappe.get_doc("Tally Settings", customer)
		return {
			"host": settings.host or "localhost",
			"port": settings.port or 9000,
			"enabled": settings.enabled,
			"connection_mode": settings.connection_mode or "Relay (TallyBridge)",
			"relay_base_url": settings.relay_base_url,
			"agent_id": settings.agent_id,
			"api_key": settings.get_password("api_key") if settings.api_key else None,
			"default_company": settings.default_company,
		}

	def get_last_xml_request(self):
		"""Proxy to get the last XML request sent to Tally"""
		return self.client.get_last_xml_request()

	@staticmethod
	def _convert_tally_date(date_str):
		"""
		Convert Tally date format (YYYYMMDD) to Frappe format (YYYY-MM-DD)

		Args:
			date_str: Date string in YYYYMMDD format

		Returns:
			str: Date in YYYY-MM-DD format or None
		"""
		if not date_str or len(date_str) != 8:
			return None
		try:
			return f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}"
		except Exception:
			return None

	@staticmethod
	def _extract_value(value, default=""):
		"""
		Extract scalar value from potentially nested dictionary structure.

		When XML elements have both text content and child elements/attributes,
		the parser returns a dict with '_text' key. This helper extracts the
		actual text value.

		Args:
			value: Value to extract (can be str, int, float, dict, or None)
			default: Default value if extraction fails

		Returns:
			Scalar value (str, int, float) or default
		"""
		if value is None:
			return default

		# If it's already a scalar value, return as-is
		if isinstance(value, (str, int, float, bool)):
			return value

		# If it's a dict, try to extract _text key
		if isinstance(value, dict):
			# Try _text key first (text content with child elements)
			if '_text' in value:
				return value['_text']
			# If no _text, might be empty element
			return default

		# For any other type, convert to string or return default
		try:
			return str(value)
		except Exception:
			return default

	@staticmethod
	def _extract_numeric_value(value, default=0):
		"""
		Extract numeric value from Tally formatted strings.

		Tally returns values like "234567 Nos", "9.48/Nos", "-2,111,103.00"
		This function extracts the numeric part.

		Args:
			value: Value to extract (can be str, int, float, dict, or None)
			default: Default value if extraction fails (default: 0)

		Returns:
			float: Numeric value or default
		"""
		if value is None:
			return default

		# If already numeric, return as-is
		if isinstance(value, (int, float)):
			return float(value)

		# If it's a dict, try to extract _text key first
		if isinstance(value, dict):
			value = value.get('_text', value)

		# Convert to string for parsing
		if not isinstance(value, str):
			try:
				return float(value)
			except (ValueError, TypeError):
				return default

		# Remove commas and extract numeric part
		# Handle formats like: "234567 Nos", "9.48/Nos", "-2,111,103.00", "123.45"
		import re
		# Remove commas
		value = value.replace(',', '')
		# Extract first number (including negative sign and decimal)
		match = re.search(r'-?\d+\.?\d*', value)
		if match:
			try:
				return float(match.group())
			except ValueError:
				return default

		return default

	def test_connection(self):
		"""
		Test connection to Tally server

		Returns:
			bool: True if connection successful, False otherwise
		"""
		try:
			return self.client.test_connection()
		except Exception as e:
			frappe.log_error(
				message=str(e), title=_("Tally Connection Error")
			)
			return False

	def get_current_company(self):
		"""
		Get current company information from Tally

		Returns:
			dict: Company information
		"""
		try:
			xml_response = self.client.get_current_company()
			return self.client.parse_xml_response(xml_response)
		except Exception as e:
			frappe.throw(_("Failed to get company info: {0}").format(str(e)))

	def get_companies(self):
		"""
		Get list of all companies in Tally

		Returns:
			list: List of company dictionaries
		"""
		try:
			xml_response = self.client.get_companies_list()
			parsed = self.client.parse_xml_response(xml_response)
			# Extract companies from parsed response
			companies = parsed.get("ENVELOPE", {}).get("BODY", {}).get("DATA", {}).get("COLLECTION", {}).get("COMPANY", [])
			if isinstance(companies, dict):
				companies = [companies]
			return companies
		except Exception as e:
			frappe.throw(_("Failed to get companies: {0}").format(str(e)))

	def get_ledgers(self, company=None):
		"""
		Get all ledgers from Tally

		Args:
			company: Company name (optional)

		Returns:
			list: List of ledger dictionaries
		"""
		try:
			xml_response = self.client.get_ledgers_list(company_name=company)
			parsed = self.client.parse_xml_response(xml_response)

			# Check if parsed response is valid
			if not isinstance(parsed, dict):
				frappe.throw(_("Invalid response from Tally: {0}").format(str(parsed)))

			# Extract ledgers from parsed response - structure may vary
			# Try different possible paths in the XML structure
			ledgers = []

			envelope = parsed.get("ENVELOPE", parsed)
			body = envelope.get("BODY", envelope)
			data = body.get("DATA", body)
			collection = data.get("COLLECTION", data)

			# Ledgers might be under LEDGER key
			ledger_data = collection.get("LEDGER", [])
			if isinstance(ledger_data, dict):
				ledger_data = [ledger_data]

			for ledger in ledger_data:
				ledgers.append({
					"name": self._extract_value(ledger.get("NAME", ledger.get("@NAME", ""))),
					"parent": self._extract_value(ledger.get("PARENT", "")),
					"guid": self._extract_value(ledger.get("GUID", "")),
					"opening_balance": self._extract_numeric_value(ledger.get("OPENINGBALANCE", 0)),
					"closing_balance": self._extract_numeric_value(ledger.get("CLOSINGBALANCE", 0)),
					"address": self._extract_value(ledger.get("ADDRESS", "")),
					"mobile": self._extract_value(ledger.get("LEDGERPHONE", ledger.get("MOBILE", ""))),
					"email": self._extract_value(ledger.get("EMAIL", "")),
					"gstin": self._extract_value(ledger.get("PARTYGSTIN", ledger.get("GSTIN", ""))),
					"pan": self._extract_value(ledger.get("INCOMETAXNUMBER", ledger.get("PAN", ""))),
				})

			return ledgers
		except Exception as e:
			frappe.throw(_("Failed to get ledgers: {0}").format(str(e)))

	def create_ledger(self, name, parent, address=None, mobile=None, gstin=None, **kwargs):
		"""
		Create a new ledger in Tally

		Args:
			name: Ledger name
			parent: Parent ledger group
			address: Address (optional)
			mobile: Mobile number (optional)
			gstin: GSTIN (optional)
			**kwargs: Additional ledger properties

		Returns:
			dict: Response from Tally
		"""
		try:
			xml_response = self.client.create_ledger(
				name=name,
				parent=parent,
				address=address,
				mobile=mobile,
				gstin=gstin
			)
			return self.client.parse_xml_response(xml_response)
		except Exception as e:
			frappe.throw(_("Failed to create ledger: {0}").format(str(e)))

	def get_stock_items(self, company=None):
		"""
		Get all stock items from Tally

		Args:
			company: Company name (optional)

		Returns:
			list: List of stock item dictionaries
		"""
		try:
			xml_response = self.client.get_stock_items_list()
			parsed = self.client.parse_xml_response(xml_response)

			# Check if parsed response is valid
			if not isinstance(parsed, dict):
				frappe.log_error(
					message=f"Invalid response from Tally: {parsed}",
					title=_("Failed to get stock items")
				)
				return []

			# Extract stock items from parsed response
			stock_items = []
			envelope = parsed.get("ENVELOPE", parsed)
			body = envelope.get("BODY", envelope)
			data = body.get("DATA", body)
			collection = data.get("COLLECTION", data)

			# Stock items might be under STOCKITEM key
			item_data = collection.get("STOCKITEM", [])
			if isinstance(item_data, dict):
				item_data = [item_data]

			for item in item_data:
				stock_items.append({
					"name": self._extract_value(item.get("NAME", item.get("@NAME", ""))),
					"alias": self._extract_value(item.get("ALIAS", "")),
					"guid": self._extract_value(item.get("GUID", "")),
					"master_id": self._extract_value(item.get("MASTERID", "")),
					"parent": self._extract_value(item.get("PARENT", "")),
					"base_units": self._extract_value(item.get("BASEUNITS", "")),
					"opening_balance": self._extract_numeric_value(item.get("OPENINGBALANCE", 0)),
					"opening_rate": self._extract_numeric_value(item.get("OPENINGRATE", 0)),
					"opening_value": self._extract_numeric_value(item.get("OPENINGVALUE", 0)),
					"current_balance": self._extract_numeric_value(item.get("CLOSINGBALANCE", 0)),
					"current_rate": self._extract_numeric_value(item.get("CLOSINGRATE", 0)),
					"current_value": self._extract_numeric_value(item.get("CLOSINGVALUE", 0)),
					"hsn_code": self._extract_value(item.get("HSNCODE", "")),
					"gst_applicable": self._extract_value(item.get("GSTAPPLICABLE", "No")),
					"gst_rate": self._extract_value(item.get("TAXCLASSIFICATIONNAME", "")),
				})

			return stock_items
		except Exception as e:
			frappe.log_error(message=str(e), title=_("Failed to get stock items"))
			return []

	def create_stock_item(self, name, category, unit, **kwargs):
		"""
		Create a new stock item in Tally

		Args:
			name: Item name
			category: Item category (not used, kept for compatibility)
			unit: Unit of measurement
			**kwargs: Additional item properties (opening_balance, hsn_code, gst_rate)

		Returns:
			dict: Response from Tally
		"""
		try:
			opening_balance = kwargs.get('opening_balance', 0)
			hsn_code = kwargs.get('hsn_code')
			gst_rate = kwargs.get('gst_rate')

			xml_response = self.client.create_stock_item(
				name=name,
				base_unit=unit,
				opening_balance=opening_balance,
				hsn_code=hsn_code,
				gst_rate=gst_rate
			)
			return self.client.parse_xml_response(xml_response)
		except Exception as e:
			frappe.throw(_("Failed to create stock item: {0}").format(str(e)))

	def get_vouchers(self, voucher_type=None, from_date=None, to_date=None, company_name=None):
		"""
		Get vouchers from Tally

		Args:
			voucher_type: Type of voucher (Sales, Purchase, etc.)
			from_date: Start date (format: YYYYMMDD) - optional, fetches all if not provided
			to_date: End date (format: YYYYMMDD) - optional, fetches all if not provided
			company_name: Company name (optional)

		Returns:
			list: List of voucher dictionaries
		"""
		try:
			if not company_name:
				company_name = self.default_company or ""

			# Use the new get_vouchers_list function (no date filter if not provided)
			xml_response = self.client.get_vouchers_list(
				company_name=company_name,
				from_date=from_date,
				to_date=to_date
			)

			parsed = self.client.parse_xml_response(xml_response)
			vouchers = self._extract_vouchers(parsed)

			# Filter by voucher_type if specified
			if voucher_type and vouchers:
				vouchers = [v for v in vouchers if v.get('voucher_type') == voucher_type]

			return vouchers
		except Exception as e:
			frappe.log_error(message=str(e), title=_("Failed to get vouchers"))
			return []

	def _extract_vouchers(self, parsed_response):
		"""Extract vouchers from parsed XML response with all details"""
		vouchers = []
		envelope = parsed_response.get("ENVELOPE", parsed_response)
		body = envelope.get("BODY", envelope)
		data = body.get("DATA", body)
		collection = data.get("COLLECTION", data)

		# Try different possible paths for voucher data
		voucher_data = collection.get("VOUCHER", data.get("VOUCHER", data.get("TALLYMESSAGE", {}).get("VOUCHER", [])))
		if isinstance(voucher_data, dict):
			voucher_data = [voucher_data]

		for voucher in voucher_data:
			# Extract ledger entries
			ledger_entries = []
			all_ledger_entries = voucher.get("ALLLEDGERENTRIES.LIST", voucher.get("ALLLEDGERENTRIES", {}).get("LIST", []))
			if isinstance(all_ledger_entries, dict):
				all_ledger_entries = [all_ledger_entries]

			for entry in all_ledger_entries:
				ledger_name = self._extract_value(entry.get("LEDGERNAME", ""))
				amount = self._extract_numeric_value(entry.get("AMOUNT", 0))
				is_debit = amount >= 0
				is_credit = amount < 0

				ledger_entries.append({
					"ledger_name": ledger_name,
					"amount": abs(amount),
					"is_debit": is_debit,
					"is_credit": is_credit
				})

			vouchers.append({
				"guid": self._extract_value(voucher.get("GUID", "")),
				"master_id": self._extract_value(voucher.get("MASTERID", "")),
				# VCHKEY is an XML ATTRIBUTE on <VOUCHER> (confirmed in the raw
				# response), not a child element - parse_xml_response prefixes
				# attributes with "@"
				"vchkey": self._extract_value(voucher.get("@VCHKEY", "")),
				# ALTERID is Tally's optimistic-concurrency token for this
				# object - sending it back on Alter appears required for
				# Tally to accept the match instead of silently creating a
				# new voucher (confirmed: Alter with correct MASTERID/
				# REMOTEID/VCHKEY but no ALTERID still created a new one).
				"alter_id": self._extract_value(voucher.get("ALTERID", "")),
				"voucher_type": self._extract_value(voucher.get("VOUCHERTYPENAME", "")),
				"voucher_number": self._extract_value(voucher.get("VOUCHERNUMBER", "")),
				"date": self._convert_tally_date(self._extract_value(voucher.get("DATE", ""))),
				"party_ledger": self._extract_value(voucher.get("PARTYLEDGERNAME", "")),
				"narration": self._extract_value(voucher.get("NARRATION", "")),
				"reference_number": self._extract_value(voucher.get("REFERENCE", "")),
				"reference_date": self._convert_tally_date(self._extract_value(voucher.get("REFERENCEDATE", ""))),
				"is_cancelled": 1 if self._extract_value(voucher.get("ISCANCELLED", "No")) == "Yes" else 0,
				"ledger_entries": ledger_entries,
			})

		return vouchers

	def create_voucher(self, voucher_type, date, ledger_entries, narration=None, **kwargs):
		"""
		Create a voucher in Tally

		Args:
			voucher_type: Type of voucher (Sales, Purchase, Receipt, Payment, Journal)
			date: Voucher date (format: YYYYMMDD)
			ledger_entries: List of ledger entry dictionaries with keys:
							- ledger_name (str)
							- is_debit (bool)
							- amount (float)
			narration: Voucher narration (optional)
			**kwargs: Additional voucher properties (company_name, voucher_number)

		Returns:
			dict: Response from Tally
		"""
		try:
			company_name = kwargs.get('company_name')
			voucher_number = kwargs.get('voucher_number')
			reference = kwargs.get('reference')
			inventory_entries = kwargs.get('inventory_entries')
			party_name = kwargs.get('party_name')
			party_gstin = kwargs.get('party_gstin')
			party_address = kwargs.get('party_address')
			party_country = kwargs.get('party_country') or 'India'
			place_of_supply = kwargs.get('place_of_supply')
			gst_registration_type = kwargs.get('gst_registration_type') or 'Regular'
			action = kwargs.get('action') or 'Create'
			master_id = kwargs.get('master_id')
			remote_id = kwargs.get('remote_id')
			vchkey = kwargs.get('vchkey')
			alter_id = kwargs.get('alter_id')

			if voucher_type.lower() == 'journal':
				xml_response = self.client.create_journal_voucher(
					company_name=company_name,
					entries=ledger_entries,
					date=date,
					voucher_number=voucher_number,
					narration=narration or ""
				)
			elif voucher_type.lower() == 'receipt':
				# For receipt vouchers, extract party and amount
				party_ledger = next((e['ledger_name'] for e in ledger_entries if not e.get('is_debit')), None)
				amount = next((e['amount'] for e in ledger_entries if not e.get('is_debit')), 0)

				xml_response = self.client.create_receipt_voucher(
					party_ledger_name=party_ledger,
					amount=amount,
					date=date,
					narration=narration or "",
					voucher_number=voucher_number
				)
			elif voucher_type.lower() == 'sales':
				# Party is whichever entry is the debit side; every other
				# entry (Sales account, CGST/SGST/IGST, ...) goes on the credit side
				party_ledger = next((e['ledger_name'] for e in ledger_entries if e.get('is_debit')), None)
				if not party_ledger:
					frappe.throw(_("A Sales voucher needs exactly one debit (party) ledger entry."))
				credit_entries = [e for e in ledger_entries if not e.get('is_debit')]

				xml_response = self.client.create_sales_voucher(
					company_name=company_name,
					party_ledger_name=party_ledger,
					entries=credit_entries,
					date=date,
					voucher_number=voucher_number,
					narration=narration or "",
					reference=reference,
					inventory_entries=inventory_entries,
					party_name=party_name,
					party_gstin=party_gstin,
					party_address=party_address,
					party_country=party_country,
					place_of_supply=place_of_supply,
					gst_registration_type=gst_registration_type,
					action=action,
					master_id=master_id,
					remote_id=remote_id,
					vchkey=vchkey,
					alter_id=alter_id
				)
			else:
				frappe.throw(_("Voucher type {0} not yet supported").format(voucher_type))

			return self.client.parse_xml_response(xml_response)
		except Exception as e:
			frappe.throw(_("Failed to create voucher: {0}").format(str(e)))

	def cancel_voucher(self, company_name, master_id, remote_id=None, voucher_type="Sales"):
		"""
		Cancel a voucher in Tally (ISCANCELLED=Yes)

		Args:
			company_name: Company name
			master_id: Tally's internal voucher ID (MASTERID)
			remote_id: Tally's own GUID for the voucher, if known
			voucher_type: VCHTYPE, default "Sales"

		Returns:
			dict: Response from Tally
		"""
		try:
			xml_response = self.client.cancel_voucher(
				company_name=company_name, master_id=master_id,
				remote_id=remote_id, voucher_type=voucher_type
			)
			return self.client.parse_xml_response(xml_response)
		except Exception as e:
			frappe.throw(_("Failed to cancel voucher: {0}").format(str(e)))

	def get_groups(self, group_type="Ledger", company_name=None):
		"""
		Get groups from Tally

		Args:
			group_type: Type of group (Ledger, Stock, etc.) - currently only Ledger is supported
			company_name: Company name (optional)

		Returns:
			list: List of group dictionaries
		"""
		try:
			xml_response = self.client.get_groups_list(company_name=company_name)
			parsed = self.client.parse_xml_response(xml_response)

			# Check if parsed response is valid
			if not isinstance(parsed, dict):
				frappe.log_error(
					message=f"Invalid response from Tally: {parsed}",
					title=_("Failed to get groups")
				)
				return []

			# Extract groups from parsed response
			groups = []
			envelope = parsed.get("ENVELOPE", parsed)
			body = envelope.get("BODY", envelope)
			data = body.get("DATA", body)
			collection = data.get("COLLECTION", data)

			# Groups might be under GROUP key
			group_data = collection.get("GROUP", [])
			if isinstance(group_data, dict):
				group_data = [group_data]

			for group in group_data:
				groups.append({
					"name": self._extract_value(group.get("NAME", group.get("@NAME", ""))),
					"parent": self._extract_value(group.get("PARENT", "")),
					"master_id": self._extract_value(group.get("MASTERID", "")),
				})

			return groups
		except Exception as e:
			frappe.log_error(message=str(e), title=_("Failed to get groups"))
			return []


@frappe.whitelist()
def test_tally_connection(customer, host=None, port=None):
	"""
	Test connection to Tally server (whitelisted for API access)

	Args:
		customer: Customer (client) this connection belongs to
		host: Tally server host (Direct mode only)
		port: Tally server port (Direct mode only)

	Returns:
		dict: Connection status
	"""
	try:
		client = TallyClient(customer=customer, host=host, port=port)
		if client.test_connection():
			return {
				"success": True,
				"message": _("Successfully connected to Tally server")
			}
		else:
			return {
				"success": False,
				"message": _("Failed to connect to Tally server")
			}
	except Exception as e:
		return {
			"success": False,
			"message": str(e)
		}
