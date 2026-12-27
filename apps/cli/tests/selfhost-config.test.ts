import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { generateEnvFile, isIpAddress } from '../src/templates/env.js'
import { mergeEnvContent, FEATURE_ENV_KEYS } from '../src/utils/env-file.js'
import { generateDockerCompose } from '../src/templates/docker-compose.js'
import type { SetupConfig } from '../src/types.js'
import { FAKE_DOCKER } from './platform.js'

const CLI_BIN = path.resolve(__dirname, '../dist/bin/learnhouse.js')

function baseConfig(over: Partial<SetupConfig> = {}): SetupConfig {
  return {
    deploymentId: 'abc123',
    installDir: '/tmp/lh',
    channel: 'stable',
    domain: 'learn.school.org',
    useHttps: false,
    httpPort: 80,
    autoSsl: false,
    useExternalDb: false,
    dbPassword: 'pw',
    useAiDatabase: false,
    useExternalRedis: false,
    orgName: 'School',
    orgSlug: 'school',
    adminEmail: 'admin@school.org',
    adminPassword: 'password123',
    aiEnabled: false,
    emailEnabled: false,
    s3Enabled: false,
    googleOAuthEnabled: false,
    ...over,
  }
}

function envMap(content: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const line of content.split('\n')) {
    const m = line.match(/^([A-Z0-9_]+)=(.*)$/)
    if (m) out[m[1]] = m[2]
  }
  return out
}

describe('generateEnvFile: public URL settings', () => {
  it('writes the HTTPS flag in the lowercase form the web app reads', () => {
    expect(envMap(generateEnvFile(baseConfig({ useHttps: true }))).NEXT_PUBLIC_LEARNHOUSE_HTTPS).toBe('true')
    expect(envMap(generateEnvFile(baseConfig())).NEXT_PUBLIC_LEARNHOUSE_HTTPS).toBe('false')
  })

  it('tells the API its public scheme, frontend domain and media URL', () => {
    const env = envMap(generateEnvFile(baseConfig({ useHttps: true })))
    expect(env.LEARNHOUSE_SSL).toBe('true')
    expect(env.LEARNHOUSE_FRONTEND_DOMAIN).toBe('learn.school.org')
    expect(env.LEARNHOUSE_MEDIA_URL).toBe('https://learn.school.org')
    expect(env.LEARNHOUSE_TENANCY).toBe('single')
  })

  it('keeps a non-default port in the frontend domain and media URL', () => {
    const env = envMap(generateEnvFile(baseConfig({ httpPort: 8080 })))
    expect(env.LEARNHOUSE_SSL).toBe('false')
    expect(env.LEARNHOUSE_FRONTEND_DOMAIN).toBe('learn.school.org:8080')
    expect(env.LEARNHOUSE_MEDIA_URL).toBe('http://learn.school.org:8080')
  })

  it('no longer writes a cookie domain (single tenancy ignores it)', () => {
    expect(generateEnvFile(baseConfig())).not.toContain('LEARNHOUSE_COOKIE_DOMAIN')
  })

  it('uses the whole IP address as the top domain', () => {
    const env = envMap(generateEnvFile(baseConfig({ domain: '203.0.113.7' })))
    expect(env.NEXT_PUBLIC_LEARNHOUSE_TOP_DOMAIN).toBe('203.0.113.7')
    expect(env.LEARNHOUSE_FRONTEND_DOMAIN).toBe('203.0.113.7')
  })

  it('writes S3 credentials and region for the S3 client', () => {
    const env = envMap(generateEnvFile(baseConfig({
      s3Enabled: true, s3BucketName: 'b', s3EndpointUrl: 'http://minio:9000',
      s3Region: 'eu-west-1', s3AccessKeyId: 'AKIA1', s3SecretAccessKey: 'shh',
    })))
    expect(env.LEARNHOUSE_CONTENT_DELIVERY_TYPE).toBe('s3api')
    expect(env.AWS_DEFAULT_REGION).toBe('eu-west-1')
    expect(env.LEARNHOUSE_S3_API_REGION).toBe('eu-west-1')
    expect(env.AWS_ACCESS_KEY_ID).toBe('AKIA1')
    expect(env.AWS_SECRET_ACCESS_KEY).toBe('shh')
  })

  it('leaves S3 credentials out when none were given (instance role)', () => {
    const out = generateEnvFile(baseConfig({ s3Enabled: true, s3BucketName: 'b' }))
    expect(out).not.toContain('AWS_ACCESS_KEY_ID')
    expect(out).not.toContain('AWS_DEFAULT_REGION')
  })

  it('isIpAddress', () => {
    expect(isIpAddress('10.0.0.1')).toBe(true)
    expect(isIpAddress('learn.school.org')).toBe(false)
    expect(isIpAddress('localhost')).toBe(false)
  })
})

describe('generateDockerCompose', () => {
  it('points server-side rendering at the API inside the container', () => {
    expect(generateDockerCompose(baseConfig())).toContain('LEARNHOUSE_INTERNAL_API_URL=http://localhost:9000')
  })
})

describe('mergeEnvContent', () => {
  const generated = 'A=new\nLEARNHOUSE_CONTENT_DELIVERY_TYPE=filesystem\n'

  it('keeps keys the new file does not write', () => {
    const out = mergeEnvContent(generated, 'A=old\nLEARNHOUSE_AI_PROVIDER=openai\n')
    expect(envMap(out)).toMatchObject({ A: 'new', LEARNHOUSE_AI_PROVIDER: 'openai' })
    expect(out).toContain('# Kept from the previous configuration')
  })

  it('drops the retired cookie domain', () => {
    expect(mergeEnvContent(generated, 'LEARNHOUSE_COOKIE_DOMAIN=.school.org\n')).not.toContain('COOKIE_DOMAIN')
  })

  it('drops feature settings the new configuration switched off', () => {
    const out = mergeEnvContent(generated, 'LEARNHOUSE_EMAIL_PROVIDER=smtp\nLEARNHOUSE_SMTP_HOST=mail\n')
    expect(out).not.toContain('LEARNHOUSE_EMAIL_PROVIDER')
    expect(out).not.toContain('LEARNHOUSE_SMTP_HOST')
  })

  it('keeps the previous value of kept keys, written or not', () => {
    const previous = 'LEARNHOUSE_CONTENT_DELIVERY_TYPE=s3api\nLEARNHOUSE_S3_API_BUCKET_NAME=b\nA=old\n'
    const env = envMap(mergeEnvContent(generated, previous, FEATURE_ENV_KEYS))
    expect(env).toMatchObject({ A: 'new', LEARNHOUSE_CONTENT_DELIVERY_TYPE: 's3api', LEARNHOUSE_S3_API_BUCKET_NAME: 'b' })
  })

  it('adds nothing when there is nothing to carry', () => {
    expect(mergeEnvContent(generated, 'A=old\n')).toBe(generated)
  })
})

describe('CLI: setup --ci HTTPS, IP domains and reconfigure', () => {
  let home: string

  beforeAll(() => { home = fs.mkdtempSync(path.join(os.tmpdir(), 'lh-selfhost-')) })
  afterAll(() => { try { fs.rmSync(home, { recursive: true, force: true }) } catch { /* ignore */ } })

  function setup(name: string, args: string[]) {
    return spawnSync('node', [CLI_BIN, 'setup', '--ci', '--name', name, '--admin-password', 'testpassword1', '--no-start', ...args], {
      encoding: 'utf-8', timeout: 30_000,
      env: { ...process.env, HOME: home, USERPROFILE: home, NO_COLOR: '1', CI: '1', LEARNHOUSE_DOCKER_BIN: FAKE_DOCKER },
      stdio: ['pipe', 'pipe', 'pipe'],
    })
  }
  const dir = (name: string) => path.join(home, '.learnhouse', name)
  const read = (name: string, file: string) => fs.readFileSync(path.join(dir(name), file), 'utf-8')

  it('rejects an unknown --https mode', () => {
    const r = setup('https-bad', ['--domain', 'learn.school.org', '--port', '9171', '--https', 'yes'])
    expect(r.status).toBe(1)
    expect(r.stdout + r.stderr).toMatch(/auto, manual or off/)
  })

  it('rejects --https on localhost', () => {
    const r = setup('https-local', ['--port', '9171', '--https', 'manual'])
    expect(r.status).toBe(1)
    expect(r.stdout + r.stderr).toMatch(/real --domain/)
  })

  it('rejects --https auto for an IP address', () => {
    const r = setup('https-ip', ['--domain', '203.0.113.7', '--port', '9171', '--https', 'auto', '--ssl-email', 'ops@school.org'])
    expect(r.status).toBe(1)
    expect(r.stdout + r.stderr).toMatch(/IP addresses/)
  })

  it('rejects --https auto without a contact email', () => {
    const r = setup('https-noemail', ['--domain', 'learn.school.org', '--port', '9171', '--https', 'auto'])
    expect(r.status).toBe(1)
    expect(r.stdout + r.stderr).toMatch(/--ssl-email/)
  })

  it('rejects an invalid --ssl-email', () => {
    const r = setup('https-bademail', ['--domain', 'learn.school.org', '--port', '9171', '--https', 'auto', '--ssl-email', 'nope'])
    expect(r.status).toBe(1)
    expect(r.stdout + r.stderr).toMatch(/--ssl-email/)
  })

  it('accepts an IP address as the domain', () => {
    const r = setup('ip', ['--domain', '203.0.113.7', '--port', '9172'])
    expect(r.status, r.stdout + r.stderr).toBe(0)
    expect(envMap(read('ip', '.env')).NEXTAUTH_URL).toBe('http://203.0.113.7:9172')
  })

  it('--https manual writes https URLs behind your own proxy', () => {
    const r = setup('manual', ['--domain', 'learn.school.org', '--port', '9173', '--https', 'manual'])
    expect(r.status, r.stdout + r.stderr).toBe(0)
    const env = envMap(read('manual', '.env'))
    expect(env.NEXTAUTH_URL).toBe('https://learn.school.org')
    expect(env.NEXT_PUBLIC_LEARNHOUSE_HTTPS).toBe('true')
    expect(read('manual', 'extra/nginx.prod.conf')).toContain('X-Forwarded-Proto https')
  })

  it('--https auto sets up Caddy with the contact email', () => {
    const r = setup('auto', ['--domain', 'learn.school.org', '--port', '9174', '--https', 'auto', '--ssl-email', 'ops@school.org'])
    expect(r.status, r.stdout + r.stderr).toBe(0)
    expect(read('auto', 'extra/Caddyfile')).toContain('email ops@school.org')
    expect(read('auto', 'docker-compose.yml')).toContain('caddy:')
    expect(JSON.parse(read('auto', 'learnhouse.config.json'))).toMatchObject({ useHttps: true, autoSsl: true })
  })

  it('re-running --ci keeps HTTPS, feature settings and hand-added keys', () => {
    expect(setup('rerun', ['--domain', 'learn.school.org', '--port', '9175', '--https', 'auto', '--ssl-email', 'ops@school.org']).status).toBe(0)
    const envPath = path.join(dir('rerun'), '.env')
    const original = fs.readFileSync(envPath, 'utf-8')
    fs.writeFileSync(envPath, original
      .replace('LEARNHOUSE_CONTENT_DELIVERY_TYPE=filesystem', 'LEARNHOUSE_CONTENT_DELIVERY_TYPE=s3api\nLEARNHOUSE_S3_API_BUCKET_NAME=media')
      + 'LEARNHOUSE_AI_PROVIDER=openai\nLEARNHOUSE_COOKIE_DOMAIN=.school.org\n')
    const secret = envMap(original).NEXTAUTH_SECRET

    const r = setup('rerun', ['--domain', 'learn.school.org', '--org-name', 'Renamed'])
    expect(r.status, r.stdout + r.stderr).toBe(0)
    const env = envMap(fs.readFileSync(envPath, 'utf-8'))
    expect(env).toMatchObject({
      NEXTAUTH_SECRET: secret,
      NEXTAUTH_URL: 'https://learn.school.org:9175',
      LEARNHOUSE_CONTENT_DELIVERY_TYPE: 's3api',
      LEARNHOUSE_S3_API_BUCKET_NAME: 'media',
      LEARNHOUSE_AI_PROVIDER: 'openai',
      LEARNHOUSE_INITIAL_ORG_NAME: 'Renamed',
    })
    expect(env.LEARNHOUSE_COOKIE_DOMAIN).toBeUndefined()
    expect(read('rerun', 'extra/Caddyfile')).toContain('email ops@school.org')
    // S3 install: no local content volume
    expect(read('rerun', 'docker-compose.yml')).not.toContain('/app/api/content')
  })

  const LIVE = [
    '--domain', 'learn.school.org', '--https', 'auto', '--ssl-email', 'ops@school.org',
    '--org-name', "Riverside's School", '--org-slug', 'riverside', '--admin-email', 'head@school.org', '--channel', 'dev',
  ]

  it('re-running --ci with one option keeps the domain, organization, admin email and channel', () => {
    expect(setup('one-option', [...LIVE, '--port', '9176']).status).toBe(0)
    const before = envMap(read('one-option', '.env'))

    const r = setup('one-option', ['--port', '9177'])
    expect(r.status, r.stdout + r.stderr).toBe(0)

    // Everything written from the domain, not just the one LEARNHOUSE_DOMAIN line
    expect(envMap(read('one-option', '.env'))).toEqual({
      ...before,
      LEARNHOUSE_DOMAIN: 'learn.school.org:9177',
      HTTP_PORT: '9177',
      NEXT_PUBLIC_LEARNHOUSE_API_URL: 'https://learn.school.org:9177/api/v1/',
      NEXT_PUBLIC_LEARNHOUSE_BACKEND_URL: 'https://learn.school.org:9177/',
      NEXT_PUBLIC_LEARNHOUSE_DOMAIN: 'learn.school.org:9177',
      NEXTAUTH_URL: 'https://learn.school.org:9177',
      LEARNHOUSE_FRONTEND_DOMAIN: 'learn.school.org:9177',
      LEARNHOUSE_MEDIA_URL: 'https://learn.school.org:9177',
      NEXT_PUBLIC_COLLAB_URL: 'wss://learn.school.org:9177/collab',
    })
    expect(before).toMatchObject({
      NEXT_PUBLIC_LEARNHOUSE_DEFAULT_ORG: 'riverside',
      LEARNHOUSE_INITIAL_ORG_SLUG: 'riverside',
      LEARNHOUSE_INITIAL_ORG_NAME: '"Riverside\'s School"',
      LEARNHOUSE_INITIAL_ADMIN_EMAIL: 'head@school.org',
    })
    expect(JSON.parse(read('one-option', 'learnhouse.config.json'))).toMatchObject({
      domain: 'learn.school.org', httpPort: 9177, orgSlug: 'riverside', channel: 'dev',
    })
    expect(read('one-option', 'extra/Caddyfile')).toMatch(/^learn\.school\.org \{$/m)
    expect(r.stdout).toContain('URL: https://learn.school.org:9177')
    expect(r.stdout).toContain('Admin: head@school.org')
  })

  it('a flag still wins over what the install has', () => {
    expect(setup('flags-win', [...LIVE, '--port', '9178']).status).toBe(0)
    const r = setup('flags-win', [
      '--domain', 'new.school.org', '--org-name', 'Hillside', '--org-slug', 'hillside',
      '--admin-email', 'new@school.org', '--channel', 'stable',
    ])
    expect(r.status, r.stdout + r.stderr).toBe(0)
    expect(envMap(read('flags-win', '.env'))).toMatchObject({
      NEXTAUTH_URL: 'https://new.school.org:9178',
      NEXT_PUBLIC_LEARNHOUSE_DEFAULT_ORG: 'hillside',
      LEARNHOUSE_INITIAL_ORG_NAME: 'Hillside',
      LEARNHOUSE_INITIAL_ORG_SLUG: 'hillside',
      LEARNHOUSE_INITIAL_ADMIN_EMAIL: 'new@school.org',
    })
    expect(JSON.parse(read('flags-win', 'learnhouse.config.json'))).toMatchObject({
      domain: 'new.school.org', orgSlug: 'hillside', channel: 'stable',
    })
  })

  it('--https auto on an existing install uses its domain and certificate contact', () => {
    expect(setup('kept-https', [...LIVE, '--port', '9179']).status).toBe(0)
    const r = setup('kept-https', ['--https', 'auto'])
    expect(r.status, r.stdout + r.stderr).toBe(0)
    expect(read('kept-https', 'extra/Caddyfile')).toMatch(/email ops@school\.org[\s\S]*^learn\.school\.org \{$/m)
  })

  it('kept values go through the same validation as flags', () => {
    expect(setup('kept-local', ['--port', '9180', '--channel', 'dev']).status).toBe(0)
    const https = setup('kept-local', ['--https', 'manual'])
    expect(https.status).toBe(1)
    expect(https.stdout + https.stderr).toMatch(/real --domain/)

    const configPath = path.join(dir('kept-local'), 'learnhouse.config.json')
    const edited = JSON.stringify({ ...JSON.parse(fs.readFileSync(configPath, 'utf-8')), domain: 'not a domain' })
    fs.writeFileSync(configPath, edited)
    const bad = setup('kept-local', [])
    expect(bad.status).toBe(1)
    expect(bad.stdout + bad.stderr).toContain('--domain "not a domain"')
    expect(fs.readFileSync(configPath, 'utf-8')).toBe(edited)
  })

  it('keeps an organization slug changed in .env and the IPv6 network', () => {
    expect(setup('kept-env', ['--port', '9181', '--channel', 'dev', '--org-slug', 'riverside', '--docker-ipv6']).status).toBe(0)
    const envPath = path.join(dir('kept-env'), '.env')
    fs.writeFileSync(envPath, fs.readFileSync(envPath, 'utf-8')
      .replace('NEXT_PUBLIC_LEARNHOUSE_DEFAULT_ORG=riverside', 'NEXT_PUBLIC_LEARNHOUSE_DEFAULT_ORG=lakeside'))

    const r = setup('kept-env', ['--org-name', 'Lakeside'])
    expect(r.status, r.stdout + r.stderr).toBe(0)
    expect(envMap(read('kept-env', '.env')).NEXT_PUBLIC_LEARNHOUSE_DEFAULT_ORG).toBe('lakeside')
    expect(JSON.parse(read('kept-env', 'learnhouse.config.json')).orgSlug).toBe('lakeside')
    expect(read('kept-env', 'docker-compose.yml')).toContain('enable_ipv6: true')
  })

  it('an install from before channels were recorded keeps following :dev', () => {
    expect(setup('old-dev', ['--port', '9182', '--channel', 'dev']).status).toBe(0)
    const configPath = path.join(dir('old-dev'), 'learnhouse.config.json')
    const { channel, ...withoutChannel } = JSON.parse(fs.readFileSync(configPath, 'utf-8'))
    expect(channel).toBe('dev')
    fs.writeFileSync(configPath, JSON.stringify(withoutChannel))

    expect(setup('old-dev', []).status).toBe(0)
    expect(JSON.parse(read('old-dev', 'learnhouse.config.json')).channel).toBe('dev')
  })
})
