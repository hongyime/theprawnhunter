import { createClient } from '@supabase/supabase-js'

const url = process.env.NEXT_PUBLIC_SUPABASE_URL?.trim()
const key = process.env.NEXT_PUBLIC_SUPABASE_KEY?.trim()

if ((!url || url.includes('example.supabase.co') || !key || key === 'build-time-placeholder-key') && process.env.NODE_ENV === 'production') {
  throw new Error('NEXT_PUBLIC_SUPABASE_URL/NEXT_PUBLIC_SUPABASE_KEY must be set to real Supabase values in production')
}

export const supabase = createClient(url || 'https://example.supabase.co', key || 'build-time-placeholder-key')
