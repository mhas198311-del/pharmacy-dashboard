-- Pharmacy sync: PURCHASE_INVOICE (read-only) - purchase-invoice HEADERS only, for
-- supplier statements and due-date tracking. Detail lines (PURCHASE_DTL_INVOICE,
-- ~122k rows) are intentionally NOT synced to keep the free-tier DB lean; add a
-- detail job later only if a drill-down needs it. Dates emitted as YYYY-MM-DD so
-- they never depend on the Oracle locale. READ ONLY + ROLLBACK; nothing written
-- to the pharmacy program. Output CSV goes to &1.
SET MARKUP CSV ON QUOTE ON
SET HEADING OFF
SET FEEDBACK OFF
SET VERIFY OFF
SET ECHO OFF
SET TERMOUT OFF
SET PAGESIZE 0
SET LINESIZE 32767
SET TRIMSPOOL ON
WHENEVER SQLERROR EXIT FAILURE ROLLBACK
SET TRANSACTION READ ONLY;
SPOOL "&1"
SELECT MED_AGENT_NO,
       INVOICE_NO,
       TO_CHAR(INVOICE_DATE, 'YYYY-MM-DD') AS INVOICE_DATE,
       TO_CHAR(DUE_DATE, 'YYYY-MM-DD')     AS DUE_DATE,
       PAYMENT_TYPE,
       TOTAL_INVOICE,
       TOTAL_DISCOUNT,
       COST_CENTER,
       PURCHASE_INVOICE_SER_NO
FROM   PURCHASE_INVOICE;
SPOOL OFF
ROLLBACK;
EXIT
