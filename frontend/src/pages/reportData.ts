/** What the server sends for the CPV report. The words themselves are decided there. */

import type { Tone } from '../components/ui';

export interface MasterChoice {
  id: number;
  name: string;
  process_id: number;
  process_name: string;
}

export interface ReportLine {
  id: number;
  number: string;
  process_name: string;
  master_id: number;
  master_name: string;
  inserted_at: string;
  called_at: string | null;
  dnc: string;
  call: string;
  disposition: string | null;
  name: string;
  mobile: string;
  reference: string;
  /** In the order of `columns`. */
  values: string[];
  attempts: { at: string; result: string }[];
  email_sent_at: string | null;
  email: string;
}

export interface ReportData {
  start: string;
  end: string;
  today: string;
  page_size: number;
  summary: {
    cases: number;
    verified: number;
    failed: number;
    not_successful: number;
    dnc_hits: number;
    emails_sent: number;
    tech_errors: number;
  };
  columns: string[];
  lines: ReportLine[];
}

export const DNC_TONES: Record<string, Tone> = {
  Clear: 'success',
  'DNC hit': 'info',
  'No data': 'success',
  'Check off': 'neutral',
  'Not checked': 'neutral',
};
export const RESULT_TONES: Record<string, Tone> = {
  'Verification success': 'success',
  'Verification failed': 'warning',
  'Call back': 'callback',
  'Call not successful': 'brand',
  'Tech error': 'danger',
};
export const EMAIL_TONES: Record<string, Tone> = {
  'Not sent': 'neutral',
  Sent: 'info',
  Failed: 'danger',
};

export const count = (number: number) => number.toLocaleString('en-US');
