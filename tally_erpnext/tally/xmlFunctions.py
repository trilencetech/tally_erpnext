import requests
import frappe
from lxml import etree as ET

class TallyClient:
    def __init__(self, tally_url="http://localhost", tally_port=9000, timeout=30,
                 relay_base_url=None, agent_id=None, api_key=None):
        """
        Initialize TallyClient with either a direct host:port (same-network
        Tally) or a TallyBridge relay (agent_id + api_key) - see
        apps/tally_erpnext/TALLYBRIDGE.md. When relay_base_url/agent_id are
        given, every request goes through the relay instead of tally_url:tally_port.

        Args:
            tally_url (str): Tally server URL (direct mode only)
            tally_port (int): Tally server port (direct mode only)
            timeout (int): Request timeout in seconds (default: 30)
            relay_base_url (str): TallyBridge relay base URL, e.g.
                https://nodejsclusters-210330-0.cloudclusters.net
            agent_id (str): This client's TallyBridge agent id
            api_key (str): This client's TallyBridge API key
        """
        self.tally_url = tally_url
        self.tally_port = tally_port
        self.timeout = timeout
        self.endpoint = f"{tally_url}:{tally_port}"
        self.last_xml_request = None

        self.relay_base_url = (relay_base_url or "").rstrip("/")
        self.agent_id = agent_id
        self.api_key = api_key
        self.use_relay = bool(self.relay_base_url and self.agent_id and self.api_key)

    def _send_request(self, xml_request):
        """
        Send XML request to Tally - via the TallyBridge relay when configured,
        else directly to self.endpoint.

        Args:
            xml_request (str): XML request string

        Returns:
            str: XML response from Tally
        """
        self.last_xml_request = xml_request

        if self.use_relay:
            url = f"{self.relay_base_url}/tally/{self.agent_id}"
            headers = {
                "Content-Type": "text/xml; charset=utf-8",
                "X-API-Key": self.api_key,
                "X-Timeout": str(self.timeout),
            }
        else:
            url = self.endpoint
            headers = {}

        try:
            frappe.logger("tally").info(f"Tally Request to {url}:")
            frappe.logger("tally").info(f"Request XML:\n{xml_request}")

            response = requests.post(
                url, data=xml_request.encode("utf-8"), headers=headers,
                timeout=self.timeout + (15 if self.use_relay else 0),
            )

            frappe.logger("tally").info(f"Tally Response Status: {response.status_code}")
            frappe.logger("tally").info(f"Response XML (FULL):\n{response.text}")

            if response.status_code == 200:
                return response.text

            if self.use_relay:
                # Relay-specific statuses carry a JSON body describing exactly
                # what went wrong - see TALLYBRIDGE.md section 1. None of
                # these should be retried automatically for an Import request.
                if response.status_code == 401:
                    error_msg = "Error: Invalid TallyBridge API key - check Tally Settings."
                elif response.status_code == 403:
                    error_msg = "Error: This API key is not authorised for this agent."
                elif response.status_code == 503:
                    error_msg = "Error: Tally/agent is offline - the client PC may be off or TallyPrime closed."
                elif response.status_code == 504:
                    error_msg = "Error: Tally request timed out - the client PC is slow to respond."
                elif response.status_code == 502:
                    error_msg = "Error: Lost connection to the client PC mid-request."
                else:
                    error_msg = f"Error: HTTP {response.status_code} - {response.text[:300]}"
            else:
                error_msg = f"Error: HTTP {response.status_code}"

            frappe.logger("tally").error(error_msg)
            frappe.logger("tally").error(f"Response Body:\n{response.text}")
            return error_msg
        except Exception as e:
            error_msg = f"Error: {str(e)}"
            frappe.logger("tally").error(f"Tally Request Exception: {error_msg}")
            frappe.logger("tally").error(f"Request was:\n{xml_request}")
            return error_msg

    def test_connection(self):
        """
        Test connection to Tally - via the relay's health/agent-status
        endpoints when configured, else a bare POST to the direct endpoint.

        Returns:
            bool: True if connection successful, False otherwise
        """
        try:
            if self.use_relay:
                resp = requests.get(
                    f"{self.relay_base_url}/tally-agents",
                    headers={"X-API-Key": self.api_key}, timeout=15,
                )
                if resp.status_code != 200:
                    return False
                agents = resp.json()
                return any(a.get("agent_id") == self.agent_id and a.get("tally_alive") for a in agents)
            response = requests.post(self.endpoint, data="")
            return response.status_code == 200
        except Exception:
            return False


    def get_current_company(self):
        """
        Get current company name from Tally
        
        Returns:
            str: Current company name
        """
        xml_request = """<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>CompanyInfo</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES />
            <TDL>
                <TDLMESSAGE>
                    <OBJECT NAME="CurrentCompany">
                        <LOCALFORMULA>CurrentCompany:##SVCURRENTCOMPANY</LOCALFORMULA>
                    </OBJECT>
                    <COLLECTION NAME="CompanyInfo">
                        <OBJECTS>CurrentCompany</OBJECTS>
                    </COLLECTION>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    # -------------------- Collections --------------------
    
    def get_sales_report(self):
        """
        Fetches all Sales Vouchers for Current Period
        
        Returns:
            str: XML response with sales vouchers
        """
        xml_request = """<ENVELOPE>
<HEADER>
<VERSION>1</VERSION>
<TALLYREQUEST>EXPORT</TALLYREQUEST>
<TYPE>COLLECTION</TYPE>
<ID>Sales Vouchers</ID>
</HEADER>
<BODY>
<DESC>
<STATICVARIABLES>
<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
</STATICVARIABLES>
<TDL>
<TDLMESSAGE>

</TDLMESSAGE>
</TDL>
</DESC>
</BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_companies_list(self, include_simple_companies=False):
        """
        Get list of companies from Tally
        
        Args:
            include_simple_companies (bool): Include simple companies in the list
            
        Returns:
            str: XML response with company list
        """
        simple_companies_value = "No" if not include_simple_companies else "Yes"
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>List of Companies</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
            <SVIsSimpleCompany>{simple_companies_value}</SVIsSimpleCompany>
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="Yes" ISOPTION="No" ISINTERNAL="No" NAME="List of Companies">
                    
                        <TYPE>Company</TYPE>
                        <NATIVEMETHOD>Name</NATIVEMETHOD>
                    </COLLECTION>
                    <ExportHeader>EmpId:5989</ExportHeader>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_ledgers_list(self, company_name=None):
        """
        Get list of ledgers from Tally
        
        Args:
            company_name (str): Company name
            
        Returns:
            str: XML response with ledgers list
        """
        company_element = f"<SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>" if company_name else ""
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>Ledgers</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
                <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                {company_element}
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="No" ISOPTION="No" ISINTERNAL="No" NAME="Ledgers">
                        <TYPE>Ledger</TYPE>
                        <NATIVEMETHOD>Address</NATIVEMETHOD>
                        <NATIVEMETHOD>Masterid</NATIVEMETHOD>
                        <NATIVEMETHOD>*</NATIVEMETHOD>
                    </COLLECTION>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_stock_items_list(self):
        """
        Get list of stock items from Tally with detailed information

        Returns:
            str: XML response with stock items list including opening balance, rate, and value
        """
        xml_request = """<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>Custom List of StockItems</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
                <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="Yes" ISOPTION="No" ISINTERNAL="No" NAME="Custom List of StockItems">
                        <TYPE>StockItem</TYPE>
                        <FETCH>NAME</FETCH>
                        <FETCH>PARENT</FETCH>
                        <FETCH>ALIAS</FETCH>
                        <FETCH>GUID</FETCH>
                        <FETCH>MASTERID</FETCH>
                        <FETCH>BASEUNITS</FETCH>
                        <FETCH>OPENINGBALANCE</FETCH>
                        <FETCH>OPENINGRATE</FETCH>
                        <FETCH>OPENINGVALUE</FETCH>
                        <FETCH>CLOSINGBALANCE</FETCH>
                        <FETCH>CLOSINGRATE</FETCH>
                        <FETCH>CLOSINGVALUE</FETCH>
                        <FETCH>HSNCODE</FETCH>
                        <FETCH>GSTAPPLICABLE</FETCH>
                        <FETCH>TAXCLASSIFICATIONNAME</FETCH>
                    </COLLECTION>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""

        return self._send_request(xml_request)
    
    def get_vouchers_by_type(self, company_name, from_date, to_date, voucher_type="Attendance"):
        """
        Get vouchers by type with detailed information

        Args:
            company_name (str): Company name
            from_date (str): From date (format: 01-Apr-2010 or YYYYMMDD)
            to_date (str): To date (format: 04-Jun-2021 or YYYYMMDD)
            voucher_type (str): Voucher type (default: Attendance)

        Returns:
            str: XML response with vouchers
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>Custom Voucher Collection</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
                <SVEXPORTFORMAT>$SysName:XML</SVEXPORTFORMAT>
                <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                <SVFROMDATE TYPE="Date">{from_date}</SVFROMDATE>
                <SVTODATE TYPE="Date">{to_date}</SVTODATE>
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="Yes" ISOPTION="No" ISINTERNAL="No" NAME="Custom Voucher Collection">
                        <TYPE>Voucher</TYPE>
                        <FILTERS>VoucherTypeFilter, DateFilter</FILTERS>
                        <FETCH>GUID</FETCH>
                        <FETCH>MASTERID</FETCH>
                        <FETCH>VCHKEY</FETCH>
                        <FETCH>ALTERID</FETCH>
                        <FETCH>VOUCHERTYPENAME</FETCH>
                        <FETCH>VOUCHERNUMBER</FETCH>
                        <FETCH>DATE</FETCH>
                        <FETCH>PARTYLEDGERNAME</FETCH>
                        <FETCH>NARRATION</FETCH>
                        <FETCH>REFERENCE</FETCH>
                        <FETCH>REFERENCEDATE</FETCH>
                        <FETCH>ISCANCELLED</FETCH>
                        <FETCH>ALLLEDGERENTRIES.LIST</FETCH>
                    </COLLECTION>
                    <SYSTEM TYPE="Formulae" NAME="VoucherTypeFilter">$VoucherTypeName = "{voucher_type}"</SYSTEM>
                    <SYSTEM TYPE="Formulae" NAME="DateFilter">$Date &gt;= @@SVFROMDATE AND $Date &lt;= @@SVTODATE</SYSTEM>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""

        return self._send_request(xml_request)

    def get_vouchers_list(self, company_name=None, from_date=None, to_date=None):
        """
        Get list of vouchers from Tally (simple version similar to get_companies_list)

        Args:
            company_name (str): Company name (optional)
            from_date (str): From date in YYYYMMDD format (optional)
            to_date (str): To date in YYYYMMDD format (optional)

        Returns:
            str: XML response with vouchers list
        """
        # Build STATICVARIABLES section
        static_vars = "<STATICVARIABLES>\n"
        if company_name:
            static_vars += f"                <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>\n"
        if from_date:
            static_vars += f"                <SVFROMDATE TYPE=\"Date\">{from_date}</SVFROMDATE>\n"
        if to_date:
            static_vars += f"                <SVTODATE TYPE=\"Date\">{to_date}</SVTODATE>\n"
        static_vars += "            </STATICVARIABLES>"

        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>List of Vouchers</ID>
    </HEADER>
    <BODY>
        <DESC>
            {static_vars}
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="Yes" ISOPTION="No" ISINTERNAL="No" NAME="List of Vouchers">
                        <TYPE>Voucher</TYPE>
                        <FETCH>GUID</FETCH>
                        <FETCH>MASTERID</FETCH>
                        <FETCH>VCHKEY</FETCH>
                        <FETCH>ALTERID</FETCH>
                        <FETCH>VOUCHERTYPENAME</FETCH>
                        <FETCH>VOUCHERNUMBER</FETCH>
                        <FETCH>DATE</FETCH>
                        <FETCH>PARTYLEDGERNAME</FETCH>
                        <FETCH>NARRATION</FETCH>
                        <FETCH>REFERENCE</FETCH>
                        <FETCH>REFERENCEDATE</FETCH>
                        <FETCH>ISCANCELLED</FETCH>
                        <FETCH>ALLLEDGERENTRIES.LIST</FETCH>
                    </COLLECTION>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""

        return self._send_request(xml_request)

    def get_groups_list(self):
        """
        Get list of groups from Tally
        
        Returns:
            str: XML response with groups list
        """
        xml_request = """<ENVELOPE>
     <HEADER>
            <VERSION>1</VERSION>
            <TALLYREQUEST>Export</TALLYREQUEST>
            <TYPE>Collection</TYPE>
            <ID>Collection of Ledgers</ID>
     </HEADER>
<BODY>
<DESC>
<TDL>
<TDLMESSAGE>
<OBJECT NAME="LicenseInfo" ISMODIFY="No" ISFIXED="No" ISINITIALIZE="No" ISOPTION="No" ISINTERNAL="No">
  <LOCALFORMULA>IsEducationalMode: $SV_LICENSE_TRIAL</LOCALFORMULA>
  <LOCALFORMULA>IsSilver: $SV_LICENSE_SILVER</LOCALFORMULA>
   <LOCALFORMULA>Folderpath:$SVCURRENTCOMPANY</LOCALFORMULA>
   <LOCALFORMULA>LicenseName:
   If $SV_LICENSE_TRIAL Then $$LocaleString:"Educational Version"  
   ELSE
   If $SV_LICENSE_SILVER Then $$LocaleString:"Silver" 
   ELSE
    If $SV_LICENSE_GOLD Then $$LocaleString:"Gold" 
   else ""</LOCALFORMULA>
  </OBJECT>
<COLLECTION NAME="Collection of Ledgers" ISMODIFY="No" ISFIXED="No" ISINITIALIZE="No" ISOPTION="No" ISINTERNAL="No">
  <OBJECTS> LicenseInfo</OBJECTS>  
  <NATIVEMETHOD>IsEducationalMode</NATIVEMETHOD>
  </COLLECTION>

  </TDLMESSAGE>
  </TDL>

</DESC>
</BODY>
</ENVELOPE>
"""
        
        return self._send_request(xml_request)
    
    def get_groups_list(self, company_name=None):
        """
        Get list of groups from Tally

        Args:
            company_name (str, optional): Company name. If None, uses the currently selected company.

        Returns:
            str: XML response with groups list
        """
        company_element = f"<SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>" if company_name else ""

        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>List of Groups</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
                <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                {company_element}
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION NAME="List of Groups" ISMODIFY="No" ISFIXED="No" ISINITIALIZE="No" ISOPTION="No" ISINTERNAL="No">
                        <TYPE>Group</TYPE>
                        <FETCH>Name, Parent, MasterID</FETCH>
                    </COLLECTION>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""

        return self._send_request(xml_request)

    # -------------------- Reports --------------------
    
    def get_payslip(self, from_date, to_date, employee_name):
        """
        Get employee payslip
        
        Args:
            from_date (str): From date (format: YYYYMMDD)
            to_date (str): To date (format: YYYYMMDD)
            employee_name (str): Employee name
            
        Returns:
            str: PDF data of payslip
        """
        xml_request = f"""<ENVELOPE>
<HEADER>
<TALLYREQUEST>Export Data</TALLYREQUEST>
</HEADER>
<BODY>
<EXPORTDATA>
<REQUESTDESC>
<REPORTNAME>SelectiveEmployeePaySlip</REPORTNAME>
<STATICVARIABLES>
<SVEXPORTFORMAT>$$SysName:pdf</SVEXPORTFORMAT>
<SVFROMDATE>{from_date}</SVFROMDATE>
<SVTODATE>{to_date}</SVTODATE>
<CostCentreName>{employee_name}</CostCentreName>
</STATICVARIABLES>
</REQUESTDESC>
</EXPORTDATA>
</BODY>
</ENVELOPE>"""
        
        try:
            # Send request specifically for this function to handle binary content
            response = requests.post(self.endpoint, data=xml_request)
            if response.status_code == 200:
                # Return raw byte content for PDF
                return response.content
            else:
                frappe.logger("tally").error(f"Error fetching payslip: HTTP {response.status_code} - {response.text[:200]}...")
                return f"Error: HTTP {response.status_code}"
        except Exception as e:
            frappe.logger("tally").exception("Error occurred during get_payslip request.")
            return f"Error: {str(e)}"
    
    def get_sales_report_voucher_register(self, from_date, to_date, company_name, voucher_type="Sales"):
        """
        Get sales report using the Voucher Register
        
        Args:
            from_date (str): From date (format: YYYYMMDD)
            to_date (str): To date (format: YYYYMMDD)
            company_name (str): Company name
            voucher_type (str): Voucher type (default: Sales)
            
        Returns:
            str: XML response with sales report
        """
        xml_request = f"""<ENVELOPE>
  <HEADER>
    <VERSION>1</VERSION>
    <TALLYREQUEST>EXPORT</TALLYREQUEST>
    <TYPE>DATA</TYPE>
    <ID>Voucher Register</ID>
  </HEADER>
  <BODY>
    <DESC>
      <STATICVARIABLES>
        <SVEXPORTFORMAT>$$SysName:xml</SVEXPORTFORMAT>
        <SVFROMDATE TYPE="DATE">{from_date}</SVFROMDATE>
        <SVTODATE TYPE="DATE">{to_date}</SVTODATE>
        <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
        <VOUCHERTYPENAME TYPE="STRING">{voucher_type}</VOUCHERTYPENAME>
      </STATICVARIABLES>
    </DESC>
  </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_bill_receivables(self, from_date, to_date, company_name):
        """
        Get bill receivables report
        
        Args:
            from_date (str): From date (format: DD-MMM-YYYY)
            to_date (str): To date (format: DD-MMM-YYYY)
            company_name (str): Company name
            
        Returns:
            str: XML response with bill receivables
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Export Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <EXPORTDATA>
            <REQUESTDESC>
                <STATICVARIABLES>
                    <SVViewName>Accounting Voucher View</SVViewName>
                    <SVFROMDATE>{from_date}</SVFROMDATE>
                    <SVTODATE>{to_date}</SVTODATE>
                    <SVEXPORTFORMAT>$$SysName:xml</SVEXPORTFORMAT>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
                <REPORTNAME>Bills Receivable</REPORTNAME>
            </REQUESTDESC>
        </EXPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_ledger_vouchers(self, from_date, to_date, ledger_name="Sales"):
        """
        Get vouchers for a specific ledger
        
        Args:
            from_date (str): From date
            to_date (str): To date
            ledger_name (str): Ledger name (default: Sales)
            
        Returns:
            str: XML response with ledger vouchers
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>Vouchers</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
                <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                <SVViewName>Accounting Voucher View</SVViewName>
                <SVFROMDATE>{from_date}</SVFROMDATE>
                <SVTODATE TYPE="Date">{to_date}</SVTODATE>
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="No" ISOPTION="No" ISINTERNAL="No" NAME="Vouchers">
                        <TYPE> Vouchers</TYPE>
                        <Childof>{ledger_name}</Childof>
                        <NATIVEMETHOD>*</NATIVEMETHOD>
                    
                    </COLLECTION>
  
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_group_vouchers(self, from_date, to_date, group_name="Sales Accounts"):
        """
        Get vouchers for a specific group
        
        Args:
            from_date (str): From date
            to_date (str): To date
            group_name (str): Group name (default: Sales Accounts)
            
        Returns:
            str: XML response with group vouchers
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>Vouchers</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
                <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                <SVViewName>Accounting Voucher View</SVViewName>
                <SVFROMDATE>{from_date}</SVFROMDATE>
                <SVTODATE TYPE="Date">{to_date}</SVTODATE>
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="No" ISOPTION="No" ISINTERNAL="No" NAME="Vouchers">
                        <TYPE> Vouchers : Group</TYPE>
                        <Childof>{group_name}</Childof>
                        <NATIVEMETHOD>*</NATIVEMETHOD>
                    
                    </COLLECTION>
  
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_stock_vouchers_summary(self, stock_item_name, explode_vnum=True, explode_flag=False):
        """
        Get stock vouchers summary
        
        Args:
            stock_item_name (str): Stock item name
            explode_vnum (bool): Include voucher numbers if True
            explode_flag (bool): Include detailed format if True
            
        Returns:
            str: XML response with stock vouchers summary
        """
        explode_vnum_value = "Yes" if explode_vnum else "No"
        explode_flag_value = "Yes" if explode_flag else "No"
        
        xml_request = f"""<ENVELOPE>
<HEADER>
<VERSION>1</VERSION>
<TALLYREQUEST>Export</TALLYREQUEST>
<TYPE>Data</TYPE>
<ID>Stock Vouchers</ID>
</HEADER>
<BODY>
<DESC>
<STATICVARIABLES>
<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
<ExplodeVNum>{explode_vnum_value}</ExplodeVNum>
<EXPLODEFLAG>{explode_flag_value}</EXPLODEFLAG>
<StockItemName>{stock_item_name}</StockItemName>
</STATICVARIABLES>
</DESC>
</BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_stock_ageing(self, stock_group_name, from_date, to_date):
        """
        Get stock ageing report
        
        Args:
            stock_group_name (str): Stock group name
            from_date (str): From date (format: DD-MMM-YYYY)
            to_date (str): To date (format: DD-MMM-YYYY)
            
        Returns:
            str: XML response with stock ageing report
        """
        xml_request = f"""<ENVELOPE>
<HEADER>
<VERSION>1</VERSION>
<TALLYREQUEST>Export</TALLYREQUEST>
<TYPE>Data</TYPE>
<ID>StockAgeing</ID>
</HEADER>
<BODY>
<DESC>
<STATICVARIABLES>
<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
<StockGroupName>{stock_group_name}</StockGroupName>
<StockAgeFrom>{from_date}</StockAgeFrom> <StockAgeTo>{to_date}</StockAgeTo> 
</STATICVARIABLES>
</DESC>
</BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_list_of_accounts(self, from_date="", to_date=""):
        """
        Get list of accounts
        
        Args:
            from_date (str): From date (format: YYMMDD)
            to_date (str): To date (format: YYMMDD)
            
        Returns:
            str: XML response with list of accounts
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Export data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <EXPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>List of Accounts</REPORTNAME>
                <STATICVARIABLES>
                    <SVFROMDATE>{from_date}</SVFROMDATE>
                    <SVTODATE>{to_date}</SVTODATE>
                    <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                </STATICVARIABLES>
            </REQUESTDESC>
        </EXPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    # -------------------- Objects --------------------
    
    def get_ledger_by_name(self, ledger_name, from_date=None, to_date=None):
        """
        Get ledger by name
        
        Args:
            ledger_name (str): Ledger name
            from_date (str, optional): From date (format: YYYYMMDD)
            to_date (str, optional): To date (format: YYYYMMDD)
            
        Returns:
            str: XML response with ledger details
        """
        date_vars = ""
        if from_date and to_date:
            date_vars = f"""<SVFROMDATE TYPE="Date">{from_date}</SVFROMDATE>
                <SVTODATE TYPE="Date">{to_date}</SVTODATE>"""
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>Ledgers</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
                <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                {date_vars}
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="No" ISOPTION="No" ISINTERNAL="No" NAME="Ledgers">
                        <TYPE>Ledger</TYPE>
                        <NATIVEMETHOD>Address</NATIVEMETHOD>
                        <NATIVEMETHOD>*</NATIVEMETHOD>
                        <FILTERS>Ledgerfilter</FILTERS>
                    </COLLECTION>
                    <SYSTEM TYPE="Formulae" NAME="Ledgerfilter">$Name="{ledger_name}"</SYSTEM>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_voucher_by_master_id(self, master_id, company_name=None):
        """
        Get voucher by master ID
        
        Args:
            master_id (str): Master ID of voucher
            company_name (str, optional): Company name
            
        Returns:
            str: XML response with voucher details
        """
        company_element = f"<SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>" if company_name else ""
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>EXPORT</TALLYREQUEST>
        <TYPE>Object</TYPE>
        <SUBTYPE>VOUCHER</SUBTYPE>
        <ID TYPE="Name">ID:'{master_id}'</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
            {company_element}
                <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                <SVViewName>Accounting Voucher View</SVViewName>
            </STATICVARIABLES>
            <FETCHLIST>
                <FETCH>*</FETCH>
                
            </FETCHLIST>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_voucher_by_number_and_date(self, voucher_date, voucher_number, company_name=None):
        """
        Get voucher by number and date
        
        Args:
            voucher_date (str): Voucher date (format: DD-MMM-YYYY)
            voucher_number (str): Voucher number
            company_name (str, optional): Company name
            
        Returns:
            str: XML response with voucher details
        """
        company_element = f"<SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>" if company_name else ""
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>EXPORT</TALLYREQUEST>
        <TYPE>Object</TYPE>
        <SUBTYPE>VOUCHER</SUBTYPE>
        <ID TYPE="Name">Date:'{voucher_date}':VoucherNumber:'{voucher_number}'</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
            {company_element}
                <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                <SVViewName>Accounting Voucher View</SVViewName>
            </STATICVARIABLES>
            <FETCHLIST>
                <FETCH>*</FETCH>
                
            </FETCHLIST>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_stock_item_by_master_id(self, master_id):
        """
        Get stock item by master ID
        
        Args:
            master_id (str): Master ID of stock item
            
        Returns:
            str: XML response with stock item details
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>CustColl</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES>
            </STATICVARIABLES>
            <TDL>
                <TDLMESSAGE>
                    <COLLECTION ISMODIFY="No" ISFIXED="No" ISINITIALIZE="No" ISOPTION="No" ISINTERNAL="No" NAME="CustColl">
                        <TYPE>masters</TYPE>
                        <NATIVEMETHOD>*</NATIVEMETHOD>
                        <FILTERS>filter</FILTERS>
                    </COLLECTION>
                    <SYSTEM TYPE="Formulae" NAME="filter">$Masterid={master_id}</SYSTEM>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)
    
    def get_license_info(self):
        """
        Get Tally license information
        
        Returns:
            str: XML response with license information
        """
        xml_request = """<ENVELOPE>
    <HEADER>
        <VERSION>1</VERSION>
        <TALLYREQUEST>Export</TALLYREQUEST>
        <TYPE>Collection</TYPE>
        <ID>LicenseInfo</ID>
    </HEADER>
    <BODY>
        <DESC>
            <STATICVARIABLES />
            <TDL>
                <TDLMESSAGE>
                    <OBJECT NAME="LicenseInfo">
                        <LOCALFORMULA>IsEducationalMode:  $$LicenseInfo:IsEducationalMode</LOCALFORMULA>
                        <LOCALFORMULA>IsSilver: $$LicenseInfo:IsSilver</LOCALFORMULA>
                        <LOCALFORMULA>IsGold: $$LicenseInfo:IsGold</LOCALFORMULA>
                        <LOCALFORMULA>PlanName: If $$LicenseInfo:IsEducationalMode Then "Educational Version" ELSE  If $$LicenseInfo:IsSilver Then "Silver" ELSE  If $$LicenseInfo:IsGold Then "Gold" else ""</LOCALFORMULA>
                        <LOCALFORMULA>SerialNumber: $$LicenseInfo:SerialNumber</LOCALFORMULA>
                        <LOCALFORMULA>AccountId:$$LicenseInfo:AccountID</LOCALFORMULA>
                        <LOCALFORMULA>IsIndian: $$LicenseInfo:IsIndian</LOCALFORMULA>
                        <LOCALFORMULA>RemoteSerialNumber: $$LicenseInfo:RemoteSerialNumber</LOCALFORMULA>
                        <LOCALFORMULA>IsRemoteAccessMode: $$LicenseInfo:IsRemoteAccessMode</LOCALFORMULA>
                        <LOCALFORMULA>IsLicClientMode: $$LicenseInfo:IsLicClientMode</LOCALFORMULA>
                        <LOCALFORMULA>AdminMailId:$$LicenseInfo:AdminEmailID</LOCALFORMULA>
                        <LOCALFORMULA>IsAdmin:$$LicenseInfo:IsAdmin</LOCALFORMULA>
                        <LOCALFORMULA>ApplicationPath:$$SysInfo:ApplicationPath</LOCALFORMULA>
                        <LOCALFORMULA>DataPath:##SVCurrentPath</LOCALFORMULA>
                        <LOCALFORMULA>UserLevel:$$cmpusername</LOCALFORMULA>
                    </OBJECT>
                    <COLLECTION NAME="LicenseInfo">
                        <OBJECTS>LicenseInfo</OBJECTS>
                    </COLLECTION>
                </TDLMESSAGE>
            </TDL>
        </DESC>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def create_ledger(self, name, parent=None, address=None, country=None, state=None, mobile=None, gstin=None):
        """
        Create a new ledger in Tally
        
        Args:
            name (str): Name of the ledger
            parent (str, optional): Parent ledger/group name. Default: None
            address (str, optional): Address of the party. Default: None
            country (str, optional): Country of residence. Default: None
            state (str, optional): State name. Default: None
            mobile (str, optional): Mobile number. Default: None
            gstin (str, optional): GST Identification Number. Default: None
            
        Returns:
            str: XML response confirming creation
        """
        # Building the optional elements
        parent_element = f"<PARENT>{parent}</PARENT>" if parent else ""
        address_element = f"<ADDRESS>{address}</ADDRESS>" if address else ""
        country_element = f"<COUNTRYOFRESIDENCE>{country}</COUNTRYOFRESIDENCE>" if country else ""
        state_element = f"<LEDSTATENAME>{state}</LEDSTATENAME>" if state else ""
        mobile_element = f"<LEDGERMOBILE>{mobile}</LEDGERMOBILE>" if mobile else ""
        gstin_element = f"<PARTYGSTIN>{gstin}</PARTYGSTIN>" if gstin else ""
        
        xml_request = f"""<ENVELOPE>
        <HEADER>
            <TALLYREQUEST>Import Data</TALLYREQUEST>
        </HEADER>
        <BODY>
            <IMPORTDATA>
                <REQUESTDESC>
                    <REPORTNAME>All Masters</REPORTNAME>
                </REQUESTDESC>
                <REQUESTDATA>
                    <TALLYMESSAGE xmlns:UDF="TallyUDF">
                        <LEDGER Action="Create">
                            <NAME>{name}</NAME>
                            {parent_element}
                            {address_element}
                            {country_element}
                            {state_element}
                            {mobile_element}
                            {gstin_element}
                        </LEDGER>
                    </TALLYMESSAGE>
                </REQUESTDATA>
            </IMPORTDATA>
        </BODY>
    </ENVELOPE>"""
        
        return self._send_request(xml_request)

    def create_receipt_voucher(self, party_ledger_name, amount, date=None, narration="", voucher_number=None):
        """
        Create a receipt voucher in Tally
        
        Args:
            party_ledger_name (str): Name of the party ledger
            amount (float): Amount to be received
            date (str, optional): Voucher date in format YYYYMMDD. Default: Today
            narration (str, optional): Narration for the voucher. Default: ""
            voucher_number (str, optional): Voucher number. Default: None (auto-generated)
            
        Returns:
            str: XML response confirming creation
        """
        # Default to today's date if not provided
        if not date:
            from datetime import datetime
            date = datetime.now().strftime("%Y%m%d")
        
        # Optional voucher number
        voucher_number_element = f"<VOUCHERNUMBER>{voucher_number}</VOUCHERNUMBER>" if voucher_number else "<VOUCHERNUMBER></VOUCHERNUMBER>"
        
        xml_request = f"""<ENVELOPE>
        <HEADER>
            <TALLYREQUEST>Import Data</TALLYREQUEST>
        </HEADER>
        <BODY>
            <IMPORTDATA>
                <REQUESTDESC>
                    <REPORTNAME>All Masters</REPORTNAME>
                </REQUESTDESC>
                <REQUESTDATA>
                    <TALLYMESSAGE xmlns:UDF="TallyUDF">
                        <VOUCHER ACTION="Create" VCHTYPE=" Receipt ">
                            <VOUCHERTYPENAME>Receipt</VOUCHERTYPENAME>
                            <DATE>{date}</DATE>
                            {voucher_number_element}
                            <PARTYLEDGERNAME>{party_ledger_name}</PARTYLEDGERNAME>
                            <NARRATION>{narration}</NARRATION>
                            <EFFECTIVEDATE>{date}</EFFECTIVEDATE>
                            <ALLLEDGERENTRIES.LIST>
                                <LEDGERNAME>{party_ledger_name}</LEDGERNAME>
                                <REMOVEZEROENTRIES>NO</REMOVEZEROENTRIES>
                                <LEDGERFROMITEM>NO</LEDGERFROMITEM>
                                <ISDEEMEDPOSITIVE>NO</ISDEEMEDPOSITIVE>
                                <AMOUNT>{amount}</AMOUNT>
                            </ALLLEDGERENTRIES.LIST>
                            <ALLLEDGERENTRIES.LIST>
                                <LEDGERNAME>Cash</LEDGERNAME>
                                <REMOVEZEROENTRIES>NO</REMOVEZEROENTRIES>
                                <LEDGERFROMITEM>NO</LEDGERFROMITEM>
                                <ISDEEMEDPOSITIVE>YES</ISDEEMEDPOSITIVE>
                                <AMOUNT>-{amount}</AMOUNT>
                            </ALLLEDGERENTRIES.LIST>
                        </VOUCHER>
                    </TALLYMESSAGE>
                </REQUESTDATA>
            </IMPORTDATA>
        </BODY>
    </ENVELOPE>"""
        
        return self._send_request(xml_request)

    def create_stock_item(self, name, base_unit, opening_balance=0, hsn_code=None, gst_rate=None):
        """
        Create a new stock item in Tally
        
        Args:
            name (str): Name of the stock item
            base_unit (str): Base unit for the stock item (e.g., "Nos", "Kg")
            opening_balance (float, optional): Opening balance quantity. Default: 0
            hsn_code (str, optional): HSN code for the item. Default: None
            gst_rate (float, optional): GST rate percentage. Default: None
            
        Returns:
            str: XML response confirming creation
        """
        # GST details are complex, only include if HSN code and GST rate are provided
        gst_details = ""
        if hsn_code and gst_rate:
            # Calculate CGST and SGST as half of the GST rate
            half_rate = gst_rate / 2
            
            gst_details = f"""
            <GSTAPPLICABLE>&#4; Applicable</GSTAPPLICABLE>
            <GSTDETAILS.LIST>
                <APPLICABLEFROM>20200401</APPLICABLEFROM>
                <CALCULATIONTYPE>On Value</CALCULATIONTYPE>
                <HSNCODE>{hsn_code}</HSNCODE>
                <TAXABILITY>Taxable</TAXABILITY>
                <STATEWISEDETAILS.LIST>
                    <STATENAME>&#4; Any</STATENAME>
                    <RATEDETAILS.LIST>
                        <GSTRATEDUTYHEAD>Central Tax</GSTRATEDUTYHEAD>
                        <GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE>
                        <GSTRATE> {half_rate}</GSTRATE>
                    </RATEDETAILS.LIST>
                    <RATEDETAILS.LIST>
                        <GSTRATEDUTYHEAD>State Tax</GSTRATEDUTYHEAD>
                        <GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE>
                        <GSTRATE> {half_rate}</GSTRATE>
                    </RATEDETAILS.LIST>
                    <RATEDETAILS.LIST>
                        <GSTRATEDUTYHEAD>Integrated Tax</GSTRATEDUTYHEAD>
                        <GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE>
                        <GSTRATE> {gst_rate}</GSTRATE>
                    </RATEDETAILS.LIST>
                    <RATEDETAILS.LIST>
                        <GSTRATEDUTYHEAD>Cess</GSTRATEDUTYHEAD>
                        <GSTRATEVALUATIONTYPE>Based on Value</GSTRATEVALUATIONTYPE>
                    </RATEDETAILS.LIST>
                </STATEWISEDETAILS.LIST>
            </GSTDETAILS.LIST>"""
        
        xml_request = f"""<ENVELOPE>
        <HEADER>
            <TALLYREQUEST>Import Data</TALLYREQUEST>
        </HEADER>
        <BODY>
            <IMPORTDATA>
                <REQUESTDESC>
                    <REPORTNAME>All Masters</REPORTNAME>
                </REQUESTDESC>
                <REQUESTDATA>
                    <TALLYMESSAGE xmlns:UDF="TallyUDF">
                        <STOCKITEM Action="Create">
                            <NAME>{name}</NAME>
                            <BASEUNITS>{base_unit}</BASEUNITS>
                            <OPENINGBALANCE>{opening_balance}</OPENINGBALANCE>
                            {gst_details}
                        </STOCKITEM>
                    </TALLYMESSAGE>
                </REQUESTDATA>
            </IMPORTDATA>
        </BODY>
    </ENVELOPE>"""
        
        return self._send_request(xml_request)

    def create_unit(self, name, is_simple_unit=True):
        """
        Create a new unit in Tally
        
        Args:
            name (str): Name of the unit (e.g., "Nos", "Kg")
            is_simple_unit (bool, optional): Whether it's a simple unit. Default: True
            
        Returns:
            str: XML response confirming creation
        """
        is_simple = "true" if is_simple_unit else "false"
        
        xml_request = f"""<ENVELOPE>
        <HEADER>
            <TALLYREQUEST>Import Data</TALLYREQUEST>
        </HEADER>
        <BODY>
            <IMPORTDATA>
                <REQUESTDESC>
                    <REPORTNAME>All Masters</REPORTNAME>
                </REQUESTDESC>
                <REQUESTDATA>
                    <TALLYMESSAGE xmlns:UDF="TallyUDF">
                        <UNIT Action="Create">
                            <ISSIMPLEUNIT>{is_simple}</ISSIMPLEUNIT>
                            <NAME>{name}</NAME>
                        </UNIT>
                    </TALLYMESSAGE>
                </REQUESTDATA>
            </IMPORTDATA>
        </BODY>
    </ENVELOPE>"""
        
        return self._send_request(xml_request)

    # Example usage of parsing XML response
    def parse_xml_response(self, xml_response):
        """
        Parse XML response from Tally

        Args:
            xml_response (str): XML response string

        Returns:
            dict: Parsed XML response as dictionary
        """
        try:
            # Log what we're trying to parse - FULL XML since it's going to file
            frappe.logger("tally").info("Parsing XML response...")
            frappe.logger("tally").debug(f"XML to parse (FULL):\n{xml_response}")

            # Check if response is an error string
            if isinstance(xml_response, str) and xml_response.startswith("Error:"):
                frappe.logger("tally").error(f"XML response is an error: {xml_response}")
                return xml_response  # Return the error string as-is

            # Use lxml's recovering parser to handle invalid XML characters from Tally
            # lxml is already available in Frappe/ERPNext (used for PDF generation)
            parser = ET.XMLParser(recover=True)
            root = ET.fromstring(xml_response.encode('utf-8'), parser=parser)
            frappe.logger("tally").debug("Parsed with lxml recovering parser")

            # Convert XML tree to nested dictionary
            def xml_to_dict(element):
                """Recursively convert XML element to dictionary"""
                result = {}

                # Add attributes
                if element.attrib:
                    for key, value in element.attrib.items():
                        result[f"@{key}"] = value

                # Process children
                children = list(element)
                if children:
                    child_dict = {}
                    for child in children:
                        child_data = xml_to_dict(child)
                        if child.tag in child_dict:
                            # If tag already exists, convert to list
                            if not isinstance(child_dict[child.tag], list):
                                child_dict[child.tag] = [child_dict[child.tag]]
                            child_dict[child.tag].append(child_data)
                        else:
                            child_dict[child.tag] = child_data
                    result.update(child_dict)

                # Add text content
                if element.text and element.text.strip():
                    if result:  # If we have children or attributes
                        result['_text'] = element.text.strip()
                    else:  # If only text content
                        return element.text.strip()

                return result if result else None

            parsed = {root.tag: xml_to_dict(root)}

            frappe.logger("tally").info(f"Successfully parsed XML response. Root tag: {root.tag}")
            frappe.logger("tally").debug(f"Parsed result keys: {list(parsed.keys())}")

            return parsed
        except ET.ParseError as e:
            error_msg = f"XML Parse Error: {str(e)}"
            frappe.logger("tally").error(error_msg)
            frappe.logger("tally").error(f"Failed XML content (FULL):\n{xml_response}")
            return error_msg
        except Exception as e:
            error_msg = f"Parse Exception: {str(e)}"
            frappe.logger("tally").error(error_msg)
            frappe.logger("tally").error(f"Failed XML content (FULL):\n{xml_response}")
            return {"error": error_msg}

    # -------------------- Company Management --------------------
    
    def create_company(self, company_name, mailing_name=None, address_list=None, state=None,
                       pincode=None, country=None, email=None, financial_year_from="20250401", # Changed default format
                       books_from="20250401", # Changed default format
                       base_currency_symbol="₹", 
                       base_currency_formal_name="Indian Rupees", enable_bill_wise=True, 
                       enable_cost_centers=False, enable_inventory=True):
        """
        Create a new company in Tally
        
        Args:
            company_name (str): Name of the company
            mailing_name (str, optional): Mailing name of the company. Default: Same as company_name
            address_list (list, optional): List of address lines. Default: None
            state (str, optional): State name. Default: None
            pincode (str, optional): Pincode. Default: None
            country (str, optional): Country name. Default: None
            email (str, optional): Email address. Default: None
            financial_year_from (str, optional): Financial year from date (format: YYYYMMDD). Default: 20250401
            books_from (str, optional): Books from date (format: YYYYMMDD). Default: 20250401
            base_currency_symbol (str, optional): Base currency symbol. Default: ₹
            base_currency_formal_name (str, optional): Base currency formal name. Default: Indian Rupees
            enable_bill_wise (bool, optional): Enable bill-wise details. Default: True
            enable_cost_centers (bool, optional): Enable cost centers. Default: False
            enable_inventory (bool, optional): Enable inventory. Default: True
            
        Returns:
            str: XML response confirming creation
        """
        # Set default mailing name if not provided
        if not mailing_name:
            mailing_name = company_name
            
        # Process optional address list
        address_element = ""
        if address_list and isinstance(address_list, list):
            address_lines = ""
            for addr in address_list:
                address_lines += f"<ADDRESS>{addr}</ADDRESS>\n"
            # Note: Tally often expects ADDRESS.LIST within the COMPANY tag directly
            address_element = f"""<ADDRESS.LIST TYPE="String">
                {address_lines}
            </ADDRESS.LIST>"""
            
        # Process other optional elements
        state_element = f"<STATENAME>{state}</STATENAME>" if state else "" # Changed tag to STATENAME
        pincode_element = f"<PINCODE>{pincode}</PINCODE>" if pincode else ""
        country_element = f"<COUNTRYNAME>{country}</COUNTRYNAME>" if country else "" # Changed tag to COUNTRYNAME
        email_element = f"<EMAIL>{email}</EMAIL>" if email else ""
        
        # Convert boolean settings to Yes/No
        bill_wise_value = "Yes" if enable_bill_wise else "No"
        cost_centers_value = "Yes" if enable_cost_centers else "No"
        inventory_value = "Yes" if enable_inventory else "No"
        
        # XML structure based on Postman collection hints and common practices
        # Using STARTINGFROM for Financial Year and BOOKSFROM for Books Beginning
        # Using YYYYMMDD date format
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                 <STATICVARIABLES>
                    
                 </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <COMPANY Action="Create">
                        <NAME>{company_name}</NAME>
                        <MAILINGNAME>{mailing_name}</MAILINGNAME>
                        {address_element}
                        {state_element}
                        {pincode_element}
                        {country_element}
                        {email_element}
                        <STARTINGFROM>{financial_year_from}</STARTINGFROM>
                        <BOOKSFROM>{books_from}</BOOKSFROM>
                        <BASECURRENCYSYMBOL>{base_currency_symbol}</BASECURRENCYSYMBOL>
                        <FORMALNAME>{base_currency_formal_name}</FORMALNAME> 
                        <ISBILLWISEON>{bill_wise_value}</ISBILLWISEON>
                        <ISCOSTCENTRESON>{cost_centers_value}</ISCOSTCENTRESON>
                        <ISINVENTORYON>{inventory_value}</ISINVENTORYON>
                    </COMPANY>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def configure_company(self, company_name, enable_inventory=None, enable_bill_wise=None, 
                         enable_cost_centers=None, enable_interest_calc=None):
        """
        Configure company features (F11 settings) in Tally
        
        Args:
            company_name (str): Name of the company
            enable_inventory (bool, optional): Enable inventory. Default: None (no change)
            enable_bill_wise (bool, optional): Enable bill-wise details. Default: None (no change)
            enable_cost_centers (bool, optional): Enable cost centers. Default: None (no change)
            enable_interest_calc (bool, optional): Enable interest calculation. Default: None (no change)
            
        Returns:
            str: XML response confirming update
        """
        # Build feature elements based on provided parameters
        features = []
        
        if enable_inventory is not None:
            inventory_value = "Yes" if enable_inventory else "No"
            features.append(f"<ISINVENTORYENABLED>{inventory_value}</ISINVENTORYENABLED>")
            
        if enable_bill_wise is not None:
            bill_wise_value = "Yes" if enable_bill_wise else "No"
            features.append(f"<ISBILLWISEON>{bill_wise_value}</ISBILLWISEON>")
            
        if enable_cost_centers is not None:
            cost_centers_value = "Yes" if enable_cost_centers else "No"
            features.append(f"<ISCOSTCENTRESON>{cost_centers_value}</ISCOSTCENTRESON>")
            
        if enable_interest_calc is not None:
            interest_value = "Yes" if enable_interest_calc else "No"
            features.append(f"<ISINTERESTON>{interest_value}</ISINTERESTON>")
            
        # If no features were specified, return early
        if not features:
            return "Error: No configuration parameters specified"
            
        features_xml = "\n".join(features)
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <COMPANY NAME="{company_name}" ACTION="Alter">
                        {features_xml}
                    </COMPANY>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def enable_gst(self, company_name, state_name, gst_registration_type="Regular", 
                  gstin=None, applicable_from="20250401"):
        """
        Enable GST for a company in Tally
        
        Args:
            company_name (str): Name of the company
            state_name (str): State name
            gst_registration_type (str, optional): GST registration type. Default: Regular
            gstin (str, optional): GST Identification Number. Default: None
            applicable_from (str, optional): GST applicable from date (format: YYYYMMDD). Default: 20250401
            
        Returns:
            str: XML response confirming update
        """
        # GSTIN is required for Regular registration
        if gst_registration_type == "Regular" and not gstin:
            return "Error: GSTIN is required for Regular GST registration type"
            
        gstin_element = f"<GSTIN>{gstin}</GSTIN>" if gstin else ""
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <COMPANY NAME="{company_name}" ACTION="Alter">
                        <ISGSTENABLED>Yes</ISGSTENABLED>
                        <STATENAME>{state_name}</STATENAME>
                        <GSTREGISTRATIONTYPE>{gst_registration_type}</GSTREGISTRATIONTYPE>
                        {gstin_element}
                        <APPLICABLEFROMGST>{applicable_from}</APPLICABLEFROMGST>
                        <SETALTERGSTDETAILS>Yes</SETALTERGSTDETAILS>
                        <HASSLABRATE>No</HASSLABRATE>
                        <HASLUTBOND>No</HASLUTBOND>
                    </COMPANY>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    # -------------------- Entity Management --------------------

    def delete_ledger(self, company_name, ledger_name):
        """
        Delete a ledger in Tally
        
        Args:
            company_name (str): Name of the company
            ledger_name (str): Name of the ledger to delete
            
        Returns:
            str: XML response confirming deletion
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <LEDGER NAME="{ledger_name}" ACTION="Delete">
                    </LEDGER>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def delete_stock_item(self, company_name, stock_item_name):
        """
        Delete a stock item in Tally
        
        Args:
            company_name (str): Name of the company
            stock_item_name (str): Name of the stock item to delete
            
        Returns:
            str: XML response confirming deletion
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <STOCKITEM NAME="{stock_item_name}" ACTION="Delete">
                    </STOCKITEM>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def update_unit(self, company_name, unit_name, decimal_places=None, gst_uqc_code=None):
        """
        Update a unit in Tally
        
        Args:
            company_name (str): Name of the company
            unit_name (str): Name of the unit to update
            decimal_places (int, optional): Number of decimal places. Default: None (no change)
            gst_uqc_code (str, optional): GST UQC code. Default: None (no change)
            
        Returns:
            str: XML response confirming update
        """
        # Build elements based on provided parameters
        elements = []
        
        if decimal_places is not None:
            elements.append(f"<DECIMALPLACES>{decimal_places}</DECIMALPLACES>")
            
        if gst_uqc_code is not None:
            elements.append(f"<ISGSTREPUOM>{gst_uqc_code}</ISGSTREPUOM>")
            
        # If no elements were specified, return early
        if not elements:
            return "Error: No update parameters specified"
            
        elements_xml = "\n".join(elements)
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <UNIT NAME="{unit_name}" ACTION="Alter">
                        {elements_xml}
                    </UNIT>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def delete_unit(self, company_name, unit_name):
        """
        Delete a unit in Tally
        
        Args:
            company_name (str): Name of the company
            unit_name (str): Name of the unit to delete
            
        Returns:
            str: XML response confirming deletion
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <UNIT NAME="{unit_name}" ACTION="Delete">
                    </UNIT>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    # -------------------- Voucher Management --------------------

    def create_journal_voucher(self, company_name, entries, date=None, voucher_number=None, 
                              narration=""):
        """
        Create a journal voucher in Tally
        
        Args:
            company_name (str): Name of the company
            entries (list): List of dictionaries with keys:
                            - ledger_name (str): Name of the ledger
                            - is_debit (bool): True for debit, False for credit
                            - amount (float): Amount (positive value)
            date (str, optional): Voucher date in format YYYYMMDD. Default: Today
            voucher_number (str, optional): Voucher number. Default: None (auto-generated)
            narration (str, optional): Narration for the voucher. Default: ""
            
        Returns:
            str: XML response confirming creation
        """
        # Default to today's date if not provided
        if not date:
            from datetime import datetime
            date = datetime.now().strftime("%Y%m%d")
        
        # Optional voucher number
        voucher_number_element = f"<VOUCHERNUMBER>{voucher_number}</VOUCHERNUMBER>" if voucher_number else ""
        
        # Create ledger entries
        ledger_entries = []
        for entry in entries:
            # For journal entries, the sign of amount and is_deemed_positive need to be set correctly
            # For debit entries: is_deemed_positive=Yes, amount=-value
            # For credit entries: is_deemed_positive=No, amount=value
            is_deemed_positive = "Yes" if entry.get('is_debit', True) else "No"
            amount = float(entry.get('amount', 0))
            
            # Adjust sign based on is_debit
            amount_value = -amount if entry.get('is_debit', True) else amount
            
            ledger_entry = f"""<ALLLEDGERENTRIES.LIST>
                <LEDGERNAME>{entry.get('ledger_name', '')}</LEDGERNAME>
                <ISDEEMEDPOSITIVE>{is_deemed_positive}</ISDEEMEDPOSITIVE>
                <AMOUNT>{amount_value}</AMOUNT>
            </ALLLEDGERENTRIES.LIST>"""
            
            ledger_entries.append(ledger_entry)
        
        ledger_entries_xml = "\n".join(ledger_entries)
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>Vouchers</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <VOUCHER VCHTYPE="Journal" ACTION="Create">
                        <DATE>{date}</DATE>
                        <VOUCHERTYPENAME>Journal</VOUCHERTYPENAME>
                        {voucher_number_element}
                        <NARRATION>{narration}</NARRATION>
                        <PERSISTEDVIEW>Accounting Voucher View</PERSISTEDVIEW>
                        {ledger_entries_xml}
                    </VOUCHER>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def create_sales_voucher(self, company_name, party_ledger_name, entries, date=None,
                              voucher_number=None, narration="", reference=None,
                              inventory_entries=None, party_name=None, party_gstin=None,
                              party_address=None, party_country="India", place_of_supply=None,
                              gst_registration_type="Regular", action="Create", master_id=None, remote_id=None,
                              vchkey=None, alter_id=None):
        """
        Create (or, with action="Alter", update) a Sales voucher in Tally
        (VCHTYPE="Sales") - unlike
        create_journal_voucher, the party ledger is passed separately
        (PARTYLEDGERNAME) and added automatically as the debit entry. Buyer
        details (name/GSTIN/address/state/country) are sent explicitly here,
        straight from the caller's own party master data, rather than relying
        on Tally to pull them from the Ledger master - omitting PARTYNAME
        specifically was found to blank the printed buyer name entirely
        (Tally's GST invoice print format reads it from this field, not by
        re-resolving PARTYLEDGERNAME), so once any of these is sent, send all
        of them.

        Args:
            company_name (str): Name of the company
            party_ledger_name (str): Customer ledger name - the Dr side
            entries (list): List of dicts for the Cr side ledgers that are
                            NOT stock-item-linked (tax ledgers - CGST/SGST/IGST):
                            - ledger_name (str)
                            - amount (float, positive)
                            - is_debit (bool, normally False for every entry here)
            date (str, optional): Voucher date in format YYYYMMDD. Default: Today
            voucher_number (str, optional): Voucher number. Default: None (auto-generated)
            narration (str, optional): Narration for the voucher. Default: ""
            reference (str, optional): Reference number (e.g. Bill No). Default: None
            inventory_entries (list, optional): one dict per Description-of-Goods
                line (a GST Item Invoice). The Stock Item master is
                auto-created inline (same request) if it doesn't already
                exist in Tally - no pre-creation needed:
                            - stock_item_name (str)
                            - sales_ledger (str) - accounting allocation for this line
                            - qty (float), rate (float), amount (float, positive)
                            - unit (str, optional, default "Nos")
                            - hsn_code (str, optional)
                            - description_lines (list[str], optional) - extra
                              lines shown under the bold item name on the printed invoice
            party_name (str, optional): Printed buyer name (PARTYNAME) - defaults
                to party_ledger_name if not given
            party_gstin (str, optional): Buyer's GSTIN
            party_address (str, optional): Buyer's address, newline-separated
            party_country (str, optional): Default "India"
            place_of_supply (str, optional): State name for PLACEOFSUPPLY/STATENAME
            gst_registration_type (str, optional): Default "Regular"
            action (str, optional): "Create" (default) or "Alter" to update an
                existing voucher.
            master_id (str, optional): Tally's own internal voucher ID
                (LASTVCHID from a prior create's response) - sent as a
                secondary hint alongside remote_id below.
            remote_id (str, optional): Tally's OWN real GUID for this voucher
                (looked up after Create, e.g. via get_vouchers - NOT a
                self-invented value, Tally ignores those) - sent as the
                REMOTEID attribute on <VOUCHER> and mirrored as a <GUID>
                child element too, matching Tally's own documented Alter
                sample (tallysolutions.com): REMOTEID == GUID == the value
                Tally assigned on create.
            vchkey (str, optional): Tally's own VCHKEY for this voucher
                (also from get_vouchers) - sent as the VCHKEY attribute on
                <VOUCHER> alongside REMOTEID, per the same documented
                sample. Only meaningful for action="Alter".
            alter_id (str, optional): Tally's own ALTERID for this voucher
                (also from get_vouchers) - Tally's optimistic-concurrency
                token for the object; sent as the <ALTERID> child element
                on Alter. Without it, Tally has been observed to silently
                create a new voucher instead of matching the existing one,
                even with correct MASTERID/REMOTEID/VCHKEY. Only meaningful
                for action="Alter".

        Returns:
            str: XML response confirming creation/update
        """
        if not date:
            from datetime import datetime
            date = datetime.now().strftime("%Y%m%d")

        voucher_number_element = f"<VOUCHERNUMBER>{voucher_number}</VOUCHERNUMBER>" if voucher_number else ""
        reference_element = f"<REFERENCE>{reference}</REFERENCE>" if reference else ""
        inventory_entries = inventory_entries or []

        # party ledger carries the full voucher value (tax entries + every
        # inventory line's amount), opposite sign to the sum of everything
        # else - same debit/credit sign convention as create_journal_voucher
        # (debit = negative AMOUNT, ISDEEMEDPOSITIVE=Yes)
        total = sum(float(entry.get('amount', 0)) for entry in entries)
        total += sum(float(inv.get('amount', 0)) for inv in inventory_entries)

        bill_ref = reference or voucher_number or ""
        bill_allocation_xml = f"""<BILLALLOCATIONS.LIST>
                    <NAME>{bill_ref}</NAME>
                    <BILLTYPE>New Ref</BILLTYPE>
                    <AMOUNT>{-total}</AMOUNT>
                </BILLALLOCATIONS.LIST>""" if bill_ref else ""

        # An Item Invoice (ISINVOICE=Yes, with ALLINVENTORYENTRIES.LIST) needs
        # its voucher-level party/tax entries tagged LEDGERENTRIES.LIST, not
        # ALLLEDGERENTRIES.LIST (that tag is for a plain accounting voucher
        # with no inventory) - matches book_print_flow/tally_export.py,
        # which imports successfully into the same Tally.
        ledger_tag = "LEDGERENTRIES.LIST" if inventory_entries else "ALLLEDGERENTRIES.LIST"

        ledger_entries = [f"""<{ledger_tag}>
                <LEDGERNAME>{party_ledger_name}</LEDGERNAME>
                <ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>
                <AMOUNT>{-total}</AMOUNT>
                {bill_allocation_xml}
            </{ledger_tag}>"""]

        for entry in entries:
            is_debit = entry.get('is_debit', False)
            is_deemed_positive = "Yes" if is_debit else "No"
            amount = float(entry.get('amount', 0))
            amount_value = -amount if is_debit else amount

            ledger_entries.append(f"""<{ledger_tag}>
                <LEDGERNAME>{entry.get('ledger_name', '')}</LEDGERNAME>
                <ISDEEMEDPOSITIVE>{is_deemed_positive}</ISDEEMEDPOSITIVE>
                <AMOUNT>{amount_value}</AMOUNT>
            </{ledger_tag}>""")

        ledger_entries_xml = "\n".join(ledger_entries)

        inventory_blocks = []
        for inv in inventory_entries:
            qty = float(inv.get('qty', 0))
            rate = float(inv.get('rate', 0))
            amount = float(inv.get('amount', 0))
            unit = inv.get('unit', 'Nos')
            description_lines = inv.get('description_lines') or []
            description_xml = "\n".join(
                f"<BASICUSERDESCRIPTION>{line}</BASICUSERDESCRIPTION>" for line in description_lines
            )
            inventory_blocks.append(f"""<ALLINVENTORYENTRIES.LIST>
                <STOCKITEMNAME>{inv.get('stock_item_name', '')}</STOCKITEMNAME>
                <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
                <ISLASTDEEMEDPOSITIVE>No</ISLASTDEEMEDPOSITIVE>
                <ISAUTONEGATE>No</ISAUTONEGATE>
                <BASICUSERDESCRIPTION.LIST TYPE="String">
                    {description_xml}
                </BASICUSERDESCRIPTION.LIST>
                <RATE>{rate}/{unit}</RATE>
                <AMOUNT>{amount}</AMOUNT>
                <ACTUALQTY>{qty} {unit}</ACTUALQTY>
                <BILLEDQTY>{qty} {unit}</BILLEDQTY>
                <ACCOUNTINGALLOCATIONS.LIST>
                    <LEDGERNAME>{inv.get('sales_ledger', '')}</LEDGERNAME>
                    <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
                    <AMOUNT>{amount}</AMOUNT>
                </ACCOUNTINGALLOCATIONS.LIST>
            </ALLINVENTORYENTRIES.LIST>""")

        inventory_entries_xml = "\n".join(inventory_blocks)
        is_invoice = "Yes" if inventory_entries else "No"
        persisted_view = "Invoice Voucher View" if inventory_entries else "Accounting Voucher View"

        # Auto-create any Stock Item masters the inventory lines reference,
        # inline in the same request, one TALLYMESSAGE per master, before the
        # voucher's own TALLYMESSAGE - same technique as book_print_flow's
        # tally_export.py. Tally's XML import treats ACTION="Create" on a
        # master whose name already exists as a no-op/update, so this is
        # safe to send unconditionally without checking Tally first.
        seen_units = set()
        master_messages = []
        for inv in inventory_entries:
            stock_item_name = inv.get('stock_item_name', '')
            item_unit = inv.get('unit', 'Nos')
            if item_unit not in seen_units:
                seen_units.add(item_unit)
                master_messages.append(f"""<TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <UNIT NAME="{item_unit}" RESERVEDNAME="">
                        <NAME>{item_unit}</NAME>
                        <ISSIMPLEUNIT>Yes</ISSIMPLEUNIT>
                    </UNIT>
                </TALLYMESSAGE>""")
            master_messages.append(f"""<TALLYMESSAGE xmlns:UDF="TallyUDF">
                <STOCKITEM NAME="{stock_item_name}" ACTION="Create" RESERVEDNAME="">
                    <NAME>{stock_item_name}</NAME>
                    <BASEUNITS>{item_unit}</BASEUNITS>
                </STOCKITEM>
            </TALLYMESSAGE>""")
        master_messages_xml = "\n".join(master_messages)

        # Buyer details, sent explicitly from the caller's own party master
        # data - printing the party's name specifically depends on PARTYNAME
        # being set (Tally's GST invoice format reads it from here, not by
        # re-resolving PARTYLEDGERNAME). No separate Consignee block is sent:
        # there's no real ship-to party distinct from the buyer in this flow,
        # and sending an identical Consignee block caused Tally's print to
        # show the address under "Consignee" instead of "Buyer".
        printed_party_name = party_name or party_ledger_name
        address_lines = [ln.strip() for ln in (party_address or "").splitlines() if ln.strip()]
        buyer_address_xml = "\n".join(
            f'<BASICBUYERADDRESS.LIST TYPE="String"><BASICBUYERADDRESS>{line}</BASICBUYERADDRESS></BASICBUYERADDRESS.LIST>'
            for line in address_lines
        )
        party_gstin_xml = f"<PARTYGSTIN>{party_gstin}</PARTYGSTIN>" if party_gstin else ""
        place_of_supply_xml = (
            f"<PLACEOFSUPPLY>{place_of_supply}</PLACEOFSUPPLY><STATENAME>{place_of_supply}</STATENAME>"
            if place_of_supply else ""
        )
        master_id_xml = f"<MASTERID>{master_id}</MASTERID>" if master_id else ""
        alter_id_xml = f"<ALTERID>{alter_id}</ALTERID>" if alter_id else ""
        # REMOTEID/VCHKEY must be ATTRIBUTES on <VOUCHER>, matching Tally's
        # own documented Alter sample exactly (tallysolutions.com) - a
        # <GUID> child ALONE is Tally's auto-generated internal field (it
        # ignores any value we send there, confirmed live), but that sample
        # sends GUID too, mirroring REMOTEID's value, so it's included here
        # as well for a Create to carry forward.
        remote_id_attr = f' REMOTEID="{remote_id}"' if remote_id else ""
        vchkey_attr = f' VCHKEY="{vchkey}"' if vchkey else ""
        guid_xml = f"<GUID>{remote_id}</GUID>" if remote_id else ""

        voucher_xml = f"""<VOUCHER VCHTYPE="Sales" ACTION="{action}"{remote_id_attr}{vchkey_attr} OBJVIEW="{persisted_view}">
                        {master_id_xml}
                        {alter_id_xml}
                        {guid_xml}
                        <DATE>{date}</DATE>
                        <EFFECTIVEDATE>{date}</EFFECTIVEDATE>
                        <VOUCHERTYPENAME>Sales</VOUCHERTYPENAME>
                        <PARTYLEDGERNAME>{party_ledger_name}</PARTYLEDGERNAME>
                        <PARTYNAME>{printed_party_name}</PARTYNAME>
                        {party_gstin_xml}
                        {buyer_address_xml}
                        <COUNTRYOFRESIDENCE>{party_country}</COUNTRYOFRESIDENCE>
                        {place_of_supply_xml}
                        <GSTREGISTRATIONTYPE>{gst_registration_type}</GSTREGISTRATIONTYPE>
                        {voucher_number_element}
                        {reference_element}
                        <NARRATION>{narration}</NARRATION>
                        <ISINVOICE>{is_invoice}</ISINVOICE>
                        <ISDELETED>No</ISDELETED>
                        <ISCANCELLED>No</ISCANCELLED>
                        <PERSISTEDVIEW>{persisted_view}</PERSISTEDVIEW>
                        {ledger_entries_xml}
                        {inventory_entries_xml}
                    </VOUCHER>"""

        # NOTE: an earlier attempt used a different DESC-based envelope for
        # Alter (TALLYREQUEST=Import, HEADER/ID=Vouchers, SVVCHIMPORTFORMAT)
        # modeled on a tallysolutions.com sample - that sample is for
        # Tally's newer REST/Developer gateway, not the classic XML-over-
        # port-9000 Import Data gateway this client actually talks to.
        # Tested live with real REMOTEID/VCHKEY values: still always
        # created a new voucher. The classic gateway's own documented way
        # to Alter is the SAME envelope as Create below, just with
        # ACTION="Alter" plus REMOTEID/VCHKEY attributes already included
        # in voucher_xml above - single envelope for both actions now.
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>Vouchers</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                {master_messages_xml}
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    {voucher_xml}
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""

        return self._send_request(xml_request)

    def update_voucher(self, company_name, master_id, narration=None, voucher_type=None):
        """
        Update a voucher in Tally using its master ID
        
        Args:
            company_name (str): Name of the company
            master_id (str): Master ID of the voucher
            narration (str, optional): New narration for the voucher. Default: None (no change)
            voucher_type (str, optional): Voucher type name. Default: None (no change)
            
        Returns:
            str: XML response confirming update
        """
        # Build elements based on provided parameters
        elements = []
        
        if narration is not None:
            elements.append(f"<NARRATION>{narration}</NARRATION>")
            
        if voucher_type is not None:
            elements.append(f"<VOUCHERTYPENAME>{voucher_type}</VOUCHERTYPENAME>")
            
        # If no elements were specified, return early
        if not elements:
            return "Error: No update parameters specified"
            
        elements_xml = "\n".join(elements)
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>Vouchers</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <VOUCHER ACTION="Alter">
                        <MASTERID>{master_id}</MASTERID>
                        {elements_xml}
                    </VOUCHER>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def cancel_voucher(self, company_name, master_id, remote_id=None, voucher_type="Sales"):
        """
        Cancel a voucher in Tally (ISCANCELLED=Yes) using its master ID (and,
        where known, its real Tally-assigned GUID - MASTERID alone was found
        unreliable for ACTION="Alter" matching, so it's included here too as
        a hedge against the same issue affecting Cancel).

        Args:
            company_name (str): Name of the company
            master_id (str): Master ID of the voucher
            remote_id (str, optional): Tally's own GUID for the voucher
            voucher_type (str, optional): VCHTYPE, default "Sales"

        Returns:
            str: XML response confirming cancellation
        """
        guid_xml = f"<GUID>{remote_id}</GUID>" if remote_id else ""
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>Vouchers</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <VOUCHER VCHTYPE="{voucher_type}" ACTION="Cancel">
                        <MASTERID>{master_id}</MASTERID>
                        {guid_xml}
                    </VOUCHER>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""

        return self._send_request(xml_request)

    # -------------------- Group Management --------------------

    def create_group(self, company_name, group_name, parent_group, 
                    enable_bill_wise=None, is_addable=True):
        """
        Create a new group in Tally
        
        Args:
            company_name (str): Name of the company
            group_name (str): Name of the group
            parent_group (str): Parent group name
            enable_bill_wise (bool, optional): Enable bill-wise details. Default: None (inherit from parent)
            is_addable (bool, optional): Allow direct entries to this group. Default: True
            
        Returns:
            str: XML response confirming creation
        """
        # Build optional elements
        bill_wise_element = ""
        if enable_bill_wise is not None:
            bill_wise_value = "Yes" if enable_bill_wise else "No"
            bill_wise_element = f"<ISBILLWISEON>{bill_wise_value}</ISBILLWISEON>"
            
        is_addable_value = "Yes" if is_addable else "No"
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <GROUP NAME="{group_name}" ACTION="Create">
                        <PARENT>{parent_group}</PARENT>
                        {bill_wise_element}
                        <ISADDABLE>{is_addable_value}</ISADDABLE>
                    </GROUP>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def update_group(self, company_name, group_name, parent_group=None, 
                    enable_bill_wise=None, is_addable=None):
        """
        Update a group in Tally
        
        Args:
            company_name (str): Name of the company
            group_name (str): Name of the group to update
            parent_group (str, optional): New parent group name. Default: None (no change)
            enable_bill_wise (bool, optional): Enable bill-wise details. Default: None (no change)
            is_addable (bool, optional): Allow direct entries to this group. Default: None (no change)
            
        Returns:
            str: XML response confirming update
        """
        # Build elements based on provided parameters
        elements = []
        
        if parent_group is not None:
            elements.append(f"<PARENT>{parent_group}</PARENT>")
            
        if enable_bill_wise is not None:
            bill_wise_value = "Yes" if enable_bill_wise else "No"
            elements.append(f"<ISBILLWISEON>{bill_wise_value}</ISBILLWISEON>")
            
        if is_addable is not None:
            is_addable_value = "Yes" if is_addable else "No"
            elements.append(f"<ISADDABLE>{is_addable_value}</ISADDABLE>")
            
        # If no elements were specified, return early
        if not elements:
            return "Error: No update parameters specified"
            
        elements_xml = "\n".join(elements)
        
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <GROUP NAME="{group_name}" ACTION="Alter">
                        {elements_xml}
                    </GROUP>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def delete_group(self, company_name, group_name):
        """
        Delete a group in Tally
        
        Args:
            company_name (str): Name of the company
            group_name (str): Name of the group to delete
            
        Returns:
            str: XML response confirming deletion
        """
        xml_request = f"""<ENVELOPE>
    <HEADER>
        <TALLYREQUEST>Import Data</TALLYREQUEST>
    </HEADER>
    <BODY>
        <IMPORTDATA>
            <REQUESTDESC>
                <REPORTNAME>All Masters</REPORTNAME>
                <STATICVARIABLES>
                    <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                </STATICVARIABLES>
            </REQUESTDESC>
            <REQUESTDATA>
                <TALLYMESSAGE xmlns:UDF="TallyUDF">
                    <GROUP NAME="{group_name}" ACTION="Delete">
                    </GROUP>
                </TALLYMESSAGE>
            </REQUESTDATA>
        </IMPORTDATA>
    </BODY>
</ENVELOPE>"""
        
        return self._send_request(xml_request)

    def list_tally_companies(self):
        """
        Retrieves a list of all companies loaded in Tally using the requests library.
        Exports the predefined collection 'List of Companies'. Requires a company to be selected first.

        Args:
            tally_url (str): The URL of the Tally XML RPC server.

        Returns:
            list: A list of company names, or an empty list if unable to connect/find.
            None: Returns None if a significant error occurs.
        """
        tally_url = self.endpoint
        frappe.logger("tally").info("Attempting to list all companies via Collection export...")
        headers = {'Content-Type': 'application/xml'}
        request_xml = """
        <ENVELOPE>
            <HEADER>
                <VERSION>1</VERSION>
                <TALLYREQUEST>Export</TALLYREQUEST>
                <TYPE>Collection</TYPE>
                <ID>List of Companies</ID>
            </HEADER>
            <BODY>
                <DESC>
                    <STATICVARIABLES>
                        <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                    </STATICVARIABLES>
                    <FETCHLIST>
                    <FETCH>Name</FETCH>
                    </FETCHLIST>
                </DESC>
            </BODY>
        </ENVELOPE>
        """

        try:
            response = requests.post(tally_url, data=request_xml.encode('utf-8'), headers=headers, timeout=20)
            response_xml = response.text
            frappe.logger("tally").debug(f"List Companies Raw Response:\n{response_xml}") # Log raw response at debug level

            if not response_xml or not response_xml.strip().startswith('<ENVELOPE>'):
                frappe.logger("tally").warning(f"Received unexpected response format listing companies: {response_xml[:100]}...")
                return None

            companies = []
            try:
                root = ET.fromstring(response_xml)

                status = root.findtext('.//HEADER/STATUS')
                if status and status.strip() != '1':
                    error_nodes = root.findall('.//BODY/DATA/LINEERROR')
                    if error_nodes:
                        errors = ", ".join([err.text.strip() for err in error_nodes if err.text])
                        frappe.logger("tally").error(f"Tally reported errors listing companies: {errors}")
                    else:
                        frappe.logger("tally").error(f"Tally returned status {status} listing companies. Response: {response_xml[:200]}...")
                    return None

                # Expecting <COLLECTION><COMPANY><NAME>...</NAME></COMPANY>...</COLLECTION>
                name_elements = root.findall('.//COLLECTION/COMPANY/NAME')
                if not name_elements:
                    # Fallback check for simpler structure just in case
                    name_elements = root.findall('.//NAME')

                for name_element in name_elements:
                    if name_element.text:
                        companies.append(name_element.text.strip())

                companies = sorted(list(set(companies)))
                frappe.logger("tally").info(f"Successfully listed companies: {companies}")
                return companies

            except ET.ParseError as e:
                frappe.logger("tally").error(f"Error parsing Tally XML response for list companies: {e}")
                frappe.logger("tally").error(f"Received Content Snippet:\n{response_xml[:500]}...")
                return None
            except Exception as e:
                frappe.logger("tally").exception("Unexpected error during XML processing for list companies.") # Log full traceback
                return None

        except requests.exceptions.ConnectionError:
            frappe.logger("tally").error(f"Connection refused. Is Tally running/configured on {tally_url}?")
            return None
        except requests.exceptions.Timeout:
            frappe.logger("tally").error(f"Request timed out connecting to Tally on {tally_url}.")
            return None
        except requests.exceptions.RequestException as e:
            error_detail = ""
            if e.response is not None:
                error_detail = f" HTTP Status: {e.response.status_code}. Response: {e.response.text[:200]}..."
            frappe.logger("tally").error(f"Request exception listing companies: {e}{error_detail}")
            return None
        except Exception as e:
            frappe.logger("tally").exception("Unexpected error occurred while listing companies.") # Log full traceback
            return None
    def select_tally_company(self, company_name):
        """
        Selects a specific company in Tally using the requests library.
        Uses the Export/Data method with SVCURRENTCOMPANY, expecting an empty ENVELOPE on success.

        Args:
            company_name (str): The exact name of the company to select.
            tally_url (str): The URL of the Tally XML RPC server.

        Returns:
            bool: True if the company was selected successfully (or assumed based on response), False otherwise.
        """
        tally_url = self.endpoint
        frappe.logger("tally").info(f"Attempting to select company: '{company_name}'")
        headers = {'Content-Type': 'application/xml'}
        request_xml = f"""
        <ENVELOPE>
            <HEADER>
                <VERSION>1</VERSION>
                <TALLYREQUEST>Export</TALLYREQUEST>
                <TYPE>Data</TYPE>
                <ID>Trial Balance</ID>
            </HEADER>
            <BODY>
                <DESC>
                    <STATICVARIABLES>
                        <SVCURRENTCOMPANY>{company_name}</SVCURRENTCOMPANY>
                        <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
                    </STATICVARIABLES>
                </DESC>
            </BODY>
        </ENVELOPE>
        """

        try:
            response = requests.post(tally_url, data=request_xml.encode('utf-8'), headers=headers, timeout=25)
            response_xml = response.text
            frappe.logger("tally").debug(f"Select Company '{company_name}' Raw Response:\n{response_xml}") # Log raw response

            # Check 1: Empty Envelope means success for this specific method
            if response_xml.strip() == "<ENVELOPE></ENVELOPE>":
                frappe.logger("tally").info(f"Received empty ENVELOPE selecting '{company_name}'. Assuming success.")
                return True

            # Check 2: Any other response format suggests failure
            frappe.logger("tally").warning(f"Did not receive expected empty ENVELOPE for select company '{company_name}'. Response: {response_xml[:200]}...")

            # Optional: Try parsing to log specific errors if present
            try:
                root = ET.fromstring(response_xml)
                status = root.findtext('.//HEADER/STATUS')
                errors = root.findall('.//BODY/DATA/LINEERROR')
                error_text = ", ".join([e.text.strip() for e in errors if e.text])
                frappe.logger("tally").warning(f"Select company '{company_name}' failed. Status: {status}. Errors: {error_text}")
            except ET.ParseError:
                frappe.logger("tally").warning(f"Select company '{company_name}' failed. Response was not valid XML.")
            except Exception as parse_e:
                frappe.logger("tally").warning(f"Select company '{company_name}' failed. Error processing unexpected response: {parse_e}")

            return False # Explicitly return False if empty envelope wasn't received

        except requests.exceptions.ConnectionError:
            frappe.logger("tally").error(f"Connection refused selecting '{company_name}'. Is Tally running/configured on {tally_url}?")
            return False
        except requests.exceptions.Timeout:
            frappe.logger("tally").error(f"Request timed out selecting '{company_name}' on {tally_url}.")
            return False
        except requests.exceptions.RequestException as e:
            error_detail = ""
            if e.response is not None:
                error_detail = f" HTTP Status: {e.response.status_code}. Response: {e.response.text[:200]}..."
            frappe.logger("tally").error(f"Request exception selecting company '{company_name}': {e}{error_detail}")
            return False
        except Exception as e:
            frappe.logger("tally").exception(f"Unexpected error occurred while selecting company '{company_name}'.") # Log full traceback
            return False

    def get_last_xml_request(self):
        """
        Get the last XML request sent to Tally (for debugging)

        Returns:
            str: Last XML request or None
        """
        return self.last_xml_request

# Example usage:
if __name__ == "__main__":
    # Create Tally client
    tally = TallyClient()
    
    # Check if Tally is running
    if tally.test_connection():
        print("Connected to Tally")
        
        # Get current company
        current_company = tally.get_current_company()
        print(f"Current company: {current_company}")
        
        # Get list of companies
        companies = tally.get_companies_list()
        print(f"Companies: {companies}")
        
        # Get list of ledgers
        ledgers = tally.get_ledgers_list("ABC Company")
        print(f"Ledgers: {ledgers}")
    else:
        print("Failed to connect to Tally")