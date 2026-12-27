import { redirect } from 'next/navigation'

// The setup checklist that lived here is gone. Reminder emails already sent
// still link to it.
export default function OnboardingPage() {
  redirect('/dash')
}
