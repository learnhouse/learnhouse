'use client'
import React from 'react'
import * as Form from '@radix-ui/react-form'
import { useTranslation } from 'react-i18next'
import { AUTH_INPUT, AuthLabel } from '@components/Auth/AuthUI'

/** Client-side check; the server refuses a missing name too. */
export function validateSignupName(values: any, requireFullName: boolean, t: any): Record<string, string> {
  if (!requireFullName) return {}
  const errors: Record<string, string> = {}
  for (const key of ['first_name', 'last_name']) {
    if (!values[key].trim()) errors[key] = t('validation.required')
  }
  return errors
}

/**
 * The name on the signup forms: one optional field, or a required first and
 * last name when the org asks for a full name.
 */
export default function SignupNameFields({ requireFullName, formik }: { requireFullName: boolean; formik: any }) {
  const { t } = useTranslation()

  if (!requireFullName) {
    return (
      <Form.Field name="name" className="grid min-w-0">
        <AuthLabel>{`${t('auth.your_name', { defaultValue: 'Your name' })} (${t('common.optional')})`}</AuthLabel>
        <Form.Control asChild>
          <input
            onChange={formik.handleChange}
            onBlur={formik.handleBlur}
            value={formik.values.name}
            type="text"
            autoComplete="name"
            maxLength={100}
            className={AUTH_INPUT}
          />
        </Form.Control>
      </Form.Field>
    )
  }

  const field = (name: 'first_name' | 'last_name', label: string, autoComplete: string) => {
    const error = formik.touched[name] && formik.errors[name]
    return (
      <Form.Field name={name} className="grid min-w-0">
        <AuthLabel error={error}>{label}</AuthLabel>
        <Form.Control asChild>
          <input
            onChange={formik.handleChange}
            onBlur={formik.handleBlur}
            value={formik.values[name]}
            type="text"
            autoComplete={autoComplete}
            maxLength={100}
            required
            aria-invalid={error ? true : undefined}
            className={AUTH_INPUT}
          />
        </Form.Control>
      </Form.Field>
    )
  }

  return (
    <div className="grid grid-cols-1 items-end gap-4 sm:grid-cols-2 sm:gap-3">
      {field('first_name', t('user.first_name'), 'given-name')}
      {field('last_name', t('user.last_name'), 'family-name')}
    </div>
  )
}
