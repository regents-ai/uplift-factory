"""Writes the Vercel React best-practices cases into
/tmp/tt-experiment-1114/vercel-react-best-practices/cases/.

    uv run --no-project python /tmp/tt-experiment-1114/scripts/cases_vercel.py

Every case is a short piece of React, Next.js or plain TypeScript written for this
experiment. It breaks exactly one rule of the Skill, and its answer is that rule's id as
SKILL.md lists it. Each snippet was written to the pattern of its rule's own file
(skill/rules/<id>.md) and checked against the other rules so that it does not also break
one of them by accident. Rules whose one-line descriptions overlap another rule too
closely to give one right answer are never answers (see NOTES.md). `wrong` is the
closest-looking other rule id.

After the first calibration pass (87 cases, 23.0% solved) four cases were dropped whose
rules SKILL.md's one-line descriptions cannot tell apart or point elsewhere
(js-index-maps, js-set-map-lookups twice, js-batch-dom-css), the second case of every
rule with two in the three lowest-impact categories was dropped (11), 11 cases were added
in the four highest-impact categories, and the first question wording, which had left
out the case's context, now carries it like the other two. 83 cases remain.

The second pass on those 83 open questions solved 20.5%, still under the 25% floor, so
each question now offers five choices: the answer, the recorded wrong answer and three
other rule ids picked by a hash of the case id (never one of the overlapping rules above),
in an order set by the same hash. The agent still needs SKILL.md to tell them apart.
"""

from __future__ import annotations

import json
import re
import shutil
import textwrap
from hashlib import sha256
from pathlib import Path

OUT = Path("/tmp/tt-experiment-1114/vercel-react-best-practices/cases")
SKILL = Path("/tmp/tt-experiment-1114/vercel-react-best-practices/skill/SKILL.md")

# Rules whose one-line descriptions overlap another rule's too closely: never an answer,
# and never one of the three extra choices.
NEVER = {
    "async-cheap-condition-before-await", "async-api-routes", "async-dependencies",
    "server-parallel-nested-fetching", "server-cache-lru", "client-event-listeners",
    "rerender-transitions", "rendering-activity", "rendering-resource-hints",
    "advanced-event-handler-refs", "advanced-use-latest",
}

ASK = [
    "Which rule from the Vercel React best practices does this {where} break?\n\n```tsx\n{code}\n```\n\nIt is one of these:\n{options}\n\nReply with the rule's id only, nothing else.",
    "Review this {where} against Vercel's React and Next.js performance rules. It breaks exactly one of them.\n\n```tsx\n{code}\n```\n\nThe rule it breaks is one of:\n{options}\n\nReply with that rule's id and nothing else.",
    "A teammate wrote this {where}:\n\n```tsx\n{code}\n```\n\nWhich one of these Vercel React best-practices rules does it break?\n{options}\n\nAnswer with the rule id only.",
]

# (id, answer, wrong, where, code)
CASES = [
    # Eliminating waterfalls
    ("account-overview-loader", "async-parallel", "async-dependencies", "data loader", """
        export async function loadAccountOverview(accountId: string) {
          const invoices = await billing.listInvoices(accountId)
          const seats = await directory.countSeats(accountId)
          const usage = await metrics.monthlyUsage(accountId)
          return { invoices, seats, usage }
        }
    """),
    ("trip-cost-quotes", "async-parallel", "async-defer-await", "helper", """
        export async function compareTripCost(trip: Trip) {
          const flight = await flights.quote(trip.origin, trip.destination, trip.dates)
          const hotel = await hotels.quote(trip.destination, trip.dates)
          return { flight, hotel, total: flight.price + hotel.price }
        }
    """),
    ("purge-cdn-regions", "async-parallel", "async-dependencies", "deploy script", """
        export async function purgeEverywhere(regions: string[], path: string) {
          for (const region of regions) {
            await cdn.purge(region, path)
          }
          return regions.length
        }
    """),
    ("report-export-format", "async-defer-await", "async-parallel", "request handler", """
        export async function exportReport(reportId: string, format: string) {
          const report = await reports.load(reportId)
          if (format !== 'csv' && format !== 'pdf') {
            return { error: 'Unsupported format' }
          }
          return render(report, format)
        }
    """),
    ("digest-dry-run", "async-defer-await", "async-parallel", "background job", """
        export async function sendDigest(userId: string, dryRun: boolean) {
          const digest = await buildDigest(userId)
          if (dryRun) {
            logger.info('dry run, nothing sent')
            return { sent: false }
          }
          await mailer.send(userId, digest)
          return { sent: true }
        }
    """),
    ("orders-page-layout", "async-suspense-boundaries", "server-parallel-fetching", "Next.js App Router page", """
        export default async function OrdersPage() {
          const orders = await getRecentOrders()
          return (
            <main>
              <header className="site-header">Acme Store</header>
              <nav className="account-nav">Profile · Orders · Addresses</nav>
              <section>
                <OrdersTable orders={orders} />
              </section>
              <footer>Need help? Contact support.</footer>
            </main>
          )
        }
    """),
    ("reviews-page-layout", "async-suspense-boundaries", "async-defer-await", "Next.js App Router page", """
        export default async function ReviewsPage({ params }: { params: { id: string } }) {
          const reviews = await getReviews(params.id)
          return (
            <div className="layout">
              <nav className="breadcrumbs">Shop / Reviews</nav>
              <h1>Customer reviews</h1>
              <p className="note">Reviews are checked before they appear.</p>
              <ReviewList reviews={reviews} />
              <aside>Bought this item? Share what you think.</aside>
            </div>
          )
        }
    """),
    # Bundle size
    ("editor-toolbar-icons", "bundle-barrel-imports", "bundle-dynamic-imports", "component in a Vite + React app", """
        import { Bold, Italic, Underline, Link } from 'lucide-react'

        export function Toolbar({ onFormat }: { onFormat: (kind: string) => void }) {
          return (
            <div role="toolbar">
              <button onClick={() => onFormat('bold')}><Bold /></button>
              <button onClick={() => onFormat('italic')}><Italic /></button>
              <button onClick={() => onFormat('underline')}><Underline /></button>
              <button onClick={() => onFormat('link')}><Link /></button>
            </div>
          )
        }
    """),
    ("sync-settings-controls", "bundle-barrel-imports", "bundle-conditional", "component in a Vite + React app", """
        import { Switch, FormControlLabel, Slider } from '@mui/material'
        import { CloudUpload } from '@mui/icons-material'

        export function SyncSettings({ settings, onChange }: SyncSettingsProps) {
          return (
            <form>
              <CloudUpload />
              <FormControlLabel
                label="Sync automatically"
                control={<Switch checked={settings.auto} onChange={(e) => onChange({ auto: e.target.checked })} />}
              />
              <Slider value={settings.minutes} min={5} max={60} onChange={(_, v) => onChange({ minutes: v as number })} />
            </form>
          )
        }
    """),
    ("post-composer-editor", "bundle-dynamic-imports", "bundle-barrel-imports", "Next.js client component", """
        'use client'
        import { MarkdownEditor } from './markdown-editor' // wraps a full code editor, about 300 KB

        export function PostComposer({ draft, onSave }: PostComposerProps) {
          return (
            <section>
              <h2>New post</h2>
              <MarkdownEditor value={draft} onSave={onSave} />
            </section>
          )
        }
    """),
    ("store-locator-map", "bundle-dynamic-imports", "bundle-defer-third-party", "Next.js client component", """
        'use client'
        import { StoreMap } from '@/components/store-map' // built on a 250 KB mapping library
        import { StoreList } from '@/components/store-list'

        export function StoreLocator({ stores }: { stores: Store[] }) {
          return (
            <div className="locator">
              <StoreList stores={stores} />
              <StoreMap stores={stores} />
            </div>
          )
        }
    """),
    ("layout-speed-insights", "bundle-defer-third-party", "bundle-dynamic-imports", "Next.js root layout", """
        import { SpeedInsights } from '@vercel/speed-insights/next'

        export default function RootLayout({ children }: { children: React.ReactNode }) {
          return (
            <html lang="en">
              <body>
                {children}
                <SpeedInsights />
              </body>
            </html>
          )
        }
    """),
    ("comment-emoji-data", "bundle-conditional", "bundle-preload", "Next.js client component", """
        'use client'
        import { useState } from 'react'
        import { EMOJI_INDEX } from './emoji-index' // 1.2 MB of emoji names and keywords

        export function CommentBox() {
          const [pickerOpen, setPickerOpen] = useState(false)
          const [text, setText] = useState('')
          return (
            <div>
              <textarea value={text} onChange={(e) => setText(e.target.value)} />
              <button onClick={() => setPickerOpen((open) => !open)}>Emoji</button>
              {pickerOpen ? <EmojiGrid index={EMOJI_INDEX} onPick={(emoji) => setText((t) => t + emoji)} /> : null}
            </div>
          )
        }
    """),
    ("photo-editor-click", "bundle-preload", "bundle-dynamic-imports", "Next.js client component (people notice a pause of about a second after pressing Edit photo, while the editor downloads)", """
        'use client'
        import dynamic from 'next/dynamic'
        import { useState } from 'react'

        const ImageEditor = dynamic(() => import('./image-editor'), { ssr: false })

        export function PhotoCard({ photo }: { photo: Photo }) {
          const [editing, setEditing] = useState(false)
          return (
            <figure>
              <img src={photo.url} alt={photo.alt} />
              <button onClick={() => setEditing(true)}>Edit photo</button>
              {editing ? <ImageEditor photo={photo} onClose={() => setEditing(false)} /> : null}
            </figure>
          )
        }
    """),
    ("widget-loader-paths", "bundle-analyzable-paths", "bundle-dynamic-imports", "server utility", """
        const WIDGETS = {
          weather: './widgets/weather',
          stocks: './widgets/stocks',
          news: './widgets/news',
        } as const

        export async function loadWidget(name: keyof typeof WIDGETS) {
          const mod = await import(WIDGETS[name])
          return mod.default
        }
    """),
    ("guides-content-folder", "bundle-analyzable-paths", "server-hoist-static-io", "Next.js server utility", """
        import path from 'node:path'
        import { readFile } from 'node:fs/promises'

        export async function readArticle(section: 'guides' | 'reference', slug: string) {
          const folder = path.join(process.cwd(), 'content', section)
          return readFile(path.join(folder, `${slug}.mdx`), 'utf8')
        }
    """),
    # Server-side performance
    ("archive-project-action", "server-auth-actions", "server-serialization", "Next.js server actions file", """
        'use server'
        import { db } from '@/lib/db'
        import { revalidatePath } from 'next/cache'

        export async function archiveProject(projectId: string) {
          await db.project.update({ where: { id: projectId }, data: { archived: true } })
          revalidatePath('/projects')
        }
    """),
    ("billing-email-action", "server-auth-actions", "server-cache-react", "Next.js server actions file", """
        'use server'
        import { z } from 'zod'
        import { db } from '@/lib/db'

        const input = z.object({ teamId: z.string().uuid(), email: z.string().email() })

        export async function setBillingEmail(values: unknown) {
          const { teamId, email } = input.parse(values)
          await db.team.update({ where: { id: teamId }, data: { billingEmail: email } })
          return { ok: true }
        }
    """),
    ("refund-order-action", "server-auth-actions", "server-after-nonblocking", "Next.js server actions file", """
        'use server'
        import { payments } from '@/lib/payments'

        export async function refundOrder(orderId: string, amountCents: number) {
          const refund = await payments.refund({ orderId, amountCents })
          return { refundId: refund.id }
        }
    """),
    ("viewer-lookup-per-request", "server-cache-react", "server-hoist-static-io", "server module (the root layout, the header and the page all call getViewer() while rendering the same request)", """
        import { auth } from '@/lib/auth'
        import { db } from '@/lib/db'

        export async function getViewer() {
          const session = await auth()
          if (!session) return null
          return db.user.findUnique({ where: { id: session.userId } })
        }
    """),
    ("team-lookup-object-arg", "server-cache-react", "server-dedup-props", "server module", """
        import { cache } from 'react'
        import { db } from '@/lib/db'

        export const getTeam = cache(async (query: { slug: string }) => {
          return db.team.findUnique({ where: { slug: query.slug } })
        })

        // app/[team]/layout.tsx and app/[team]/page.tsx both call:
        //   const team = await getTeam({ slug: params.team })
    """),
    ("og-image-font-read", "server-hoist-static-io", "server-cache-react", "Next.js route handler", """
        import { ImageResponse } from 'next/og'
        import { readFile } from 'node:fs/promises'
        import path from 'node:path'

        export async function GET(request: Request) {
          const title = new URL(request.url).searchParams.get('title') ?? 'Untitled'
          const font = await readFile(path.join(process.cwd(), 'assets/Geist-Bold.ttf'))
          return new ImageResponse(<div style={{ fontSize: 64 }}>{title}</div>, {
            width: 1200,
            height: 630,
            fonts: [{ name: 'Geist', data: font }],
          })
        }
    """),
    ("price-quote-config", "server-hoist-static-io", "server-no-shared-module-state", "Next.js route handler", """
        import { readFile } from 'node:fs/promises'
        import path from 'node:path'

        export async function GET(request: Request) {
          const { searchParams } = new URL(request.url)
          const plan = searchParams.get('plan') ?? 'basic'
          const seats = Number(searchParams.get('seats') ?? 1)
          const pricing = JSON.parse(await readFile(path.join(process.cwd(), 'config/pricing.json'), 'utf8'))
          return Response.json({ total: pricing[plan].perSeat * seats })
        }
    """),
    ("locale-module-variable", "server-no-shared-module-state", "server-hoist-static-io", "set of Server Components", """
        let requestLocale = 'en'

        export default async function LocaleLayout({ children, params }: { children: React.ReactNode; params: { locale: string } }) {
          requestLocale = params.locale
          return <div lang={params.locale}>{children}</div>
        }

        export function PriceTag({ cents }: { cents: number }) {
          return <span>{formatPrice(cents, requestLocale)}</span>
        }
    """),
    ("tenant-module-variable", "server-no-shared-module-state", "server-cache-react", "server module (each page calls resolveTenant() first, and components read tenantName() later in the same render)", """
        let currentTenant: Tenant | null = null

        export async function resolveTenant(host: string) {
          currentTenant = await db.tenant.findUnique({ where: { host } })
          return currentTenant
        }

        export function tenantName() {
          return currentTenant?.name ?? 'Unknown'
        }
    """),
    ("avatar-menu-account", "server-serialization", "server-dedup-props", "Server Component and the client component it renders", """
        // app/settings/page.tsx (Server Component)
        export default async function SettingsPage() {
          const account = await getAccount() // about 60 fields, including billing history
          return <AvatarMenu account={account} />
        }

        // components/avatar-menu.tsx
        'use client'
        export function AvatarMenu({ account }: { account: Account }) {
          return <button className="avatar">{account.initials}</button>
        }
    """),
    ("catalog-grid-products", "server-serialization", "server-dedup-props", "Server Component and the client component it renders", """
        // app/catalog/page.tsx (Server Component)
        export default async function CatalogPage() {
          const products = await getProducts() // each has a long description, specs, stock history and supplier notes
          return <ProductGrid products={products} />
        }

        // components/product-grid.tsx
        'use client'
        export function ProductGrid({ products }: { products: Product[] }) {
          return (
            <ul>
              {products.map((p) => (
                <li key={p.id}>{p.name} · {p.price}</li>
              ))}
            </ul>
          )
        }
    """),
    ("tag-cloud-two-lists", "server-dedup-props", "server-serialization", "Server Component", """
        // app/tags/page.tsx (Server Component); TagCloud is a client component
        export default async function TagsPage() {
          const tags = await getTagNames() // string[]
          return <TagCloud tags={tags} alphabetical={tags.toSorted()} />
        }
    """),
    ("inbox-messages-wait", "server-parallel-fetching", "async-suspense-boundaries", "Next.js App Router page", """
        export default async function InboxPage() {
          const folders = await getFolders()
          return (
            <div className="inbox">
              <FolderList folders={folders} />
              <MessageList />
            </div>
          )
        }

        async function MessageList() {
          const messages = await getMessages()
          return <ul>{messages.map((m) => <li key={m.id}>{m.subject}</li>)}</ul>
        }
    """),
    ("document-patch-audit", "server-after-nonblocking", "js-request-idle-callback", "Next.js route handler", """
        export async function PATCH(request: Request, { params }: { params: { id: string } }) {
          const changes = await request.json()
          const doc = await documents.update(params.id, changes)
          await auditLog.write({ documentId: doc.id, version: doc.version, actor: doc.updatedBy })
          return Response.json(doc)
        }
    """),
    ("signup-tracking-await", "server-after-nonblocking", "async-defer-await", "Next.js route handler", """
        export async function POST(request: Request) {
          const { email, name } = await request.json()
          const user = await users.create({ email, name })
          await analytics.track('signed_up', { userId: user.id, plan: user.plan })
          return Response.json({ id: user.id }, { status: 201 })
        }
    """),
    # Client-side data fetching
    ("member-count-fetch", "client-swr-dedup", "rerender-derived-state-no-effect", "client component (it appears in the header, the sidebar and the settings panel at once)", """
        'use client'
        import { useEffect, useState } from 'react'

        export function MemberCount({ teamId }: { teamId: string }) {
          const [members, setMembers] = useState<Member[]>([])
          useEffect(() => {
            fetch(`/api/teams/${teamId}/members`)
              .then((res) => res.json())
              .then(setMembers)
          }, [teamId])
          return <span>{members.length} members</span>
        }
    """),
    ("exchange-rates-hook", "client-swr-dedup", "advanced-init-once", "React hook (PriceTag, CartTotal and CurrencySwitcher all call it on the same page)", """
        import { useEffect, useState } from 'react'

        export function useExchangeRates() {
          const [rates, setRates] = useState<Record<string, number> | null>(null)
          useEffect(() => {
            let cancelled = false
            fetch('/api/rates')
              .then((res) => res.json())
              .then((data) => {
                if (!cancelled) setRates(data)
              })
            return () => {
              cancelled = true
            }
          }, [])
          return rates
        }
    """),
    ("carousel-touch-tracking", "client-passive-event-listeners", "client-event-listeners", "client component", """
        'use client'
        import { useEffect, useRef } from 'react'

        export function Carousel({ slides }: { slides: Slide[] }) {
          const trackRef = useRef<HTMLDivElement>(null)
          useEffect(() => {
            const track = trackRef.current
            if (!track) return
            const onTouchStart = (e: TouchEvent) => metrics.count('carousel_touch', e.touches.length)
            track.addEventListener('touchstart', onTouchStart)
            return () => track.removeEventListener('touchstart', onTouchStart)
          }, [])
          return (
            <div ref={trackRef} className="track">
              {slides.map((s) => <SlideCard key={s.id} slide={s} />)}
            </div>
          )
        }
    """),
    ("map-wheel-hint", "client-passive-event-listeners", "rerender-use-ref-transient-values", "client component", """
        'use client'
        import { useEffect, useRef, useState } from 'react'

        export function MapCanvas() {
          const canvasRef = useRef<HTMLCanvasElement>(null)
          const [showHint, setShowHint] = useState(false)
          useEffect(() => {
            const canvas = canvasRef.current
            if (!canvas) return
            const onWheel = (e: WheelEvent) => {
              if (!e.ctrlKey) setShowHint(true)
            }
            canvas.addEventListener('wheel', onWheel)
            return () => canvas.removeEventListener('wheel', onWheel)
          }, [])
          return (
            <div className="map">
              <canvas ref={canvasRef} />
              {showHint ? <p className="hint">Hold Ctrl to zoom</p> : null}
            </div>
          )
        }
    """),
    ("saved-search-storage", "client-localstorage-schema", "js-cache-storage", "browser module", """
        export function rememberSearch(user: CurrentUser, filters: SearchFilters) {
          localStorage.setItem('search', JSON.stringify({ user, filters }))
        }

        export function recallSearch() {
          return JSON.parse(localStorage.getItem('search') ?? 'null')
        }
    """),
    # Re-render optimisation
    ("copy-link-view-param", "rerender-defer-reads", "rerender-derived-state", "Next.js client component", """
        'use client'
        import { useSearchParams } from 'next/navigation'

        export function CopyLinkButton({ docId }: { docId: string }) {
          const searchParams = useSearchParams()
          const copy = () => {
            const view = searchParams.get('view') ?? 'default'
            navigator.clipboard.writeText(`${location.origin}/docs/${docId}?view=${view}`)
          }
          return <button onClick={copy}>Copy link</button>
        }
    """),
    ("sales-chart-before-loading", "rerender-memo", "rerender-simple-expression-in-memo", "React component", """
        function SalesWidget({ sales, loading }: { sales: Sale[]; loading: boolean }) {
          const chart = useMemo(() => {
            const series = buildSeries(sales) // walks every sale
            return <LineChart series={series} />
          }, [sales])

          if (loading) return <Spinner />
          return <Card title="Sales">{chart}</Card>
        }
    """),
    ("data-table-hidden-columns", "rerender-memo-with-default-value", "rendering-hoist-jsx", "React component", """
        const DataTable = memo(function DataTable({
          rows,
          hiddenColumns = [],
        }: {
          rows: Row[]
          hiddenColumns?: string[]
        }) {
          const columns = useMemo(() => columnsWithout(hiddenColumns), [hiddenColumns])
          return <Table columns={columns} rows={rows} />
        })

        // used as <DataTable rows={rows} />
    """),
    ("channel-subscription-deps", "rerender-dependencies", "rerender-split-combined-hooks", "React component", """
        function ChannelSubscriber({ channel }: { channel: Channel }) {
          useEffect(() => {
            const unsubscribe = realtime.subscribe(channel.id)
            return unsubscribe
          }, [channel])
          return null
        }
    """),
    ("back-to-top-scroll", "rerender-derived-state", "rerender-use-ref-transient-values", "React component", """
        function BackToTop() {
          const scrollY = useScrollY() // updates on every scroll event
          const visible = scrollY > 600
          return visible ? <button onClick={() => window.scrollTo({ top: 0 })}>Back to top</button> : null
        }
    """),
    ("cart-total-effect", "rerender-derived-state-no-effect", "rerender-dependencies", "React component", """
        function CartSummary({ items }: { items: CartItem[] }) {
          const [total, setTotal] = useState(0)
          useEffect(() => {
            setTotal(items.reduce((sum, item) => sum + item.price * item.quantity, 0))
          }, [items])
          return <p>Total: {formatMoney(total)}</p>
        }
    """),
    ("stepper-callbacks", "rerender-functional-setstate", "rerender-dependencies", "React component", """
        function Stepper() {
          const [count, setCount] = useState(0)
          const increment = useCallback(() => setCount(count + 1), [count])
          const decrement = useCallback(() => setCount(count - 1), [count])
          return <Controls value={count} onIncrement={increment} onDecrement={decrement} />
        }
    """),
    ("draft-editor-parse", "rerender-lazy-state-init", "rerender-memo", "React component", """
        function DraftEditor({ initialMarkdown }: { initialMarkdown: string }) {
          const [doc, setDoc] = useState(parseMarkdownToTree(initialMarkdown)) // parses the whole draft
          return <Editor doc={doc} onChange={setDoc} />
        }
    """),
    ("submit-disabled-memo", "rerender-simple-expression-in-memo", "rerender-memo", "React component", """
        function SubmitButton({ form }: { form: FormState }) {
          const disabled = useMemo(() => form.submitting || !form.valid, [form.submitting, form.valid])
          return <button disabled={disabled}>Save</button>
        }
    """),
    ("leaderboard-rank-highlight", "rerender-split-combined-hooks", "rerender-dependencies", "React component", """
        function Leaderboard({ scores, highlightId }: { scores: Score[]; highlightId: string }) {
          const view = useMemo(() => {
            const ranked = rankPlayers(scores) // ranks thousands of players
            const highlighted = ranked.findIndex((p) => p.id === highlightId)
            return { ranked, highlighted }
          }, [scores, highlightId])
          return <RankTable players={view.ranked} highlightedRow={view.highlighted} />
        }
    """),
    ("place-order-effect", "rerender-move-effect-to-event", "rerender-derived-state-no-effect", "React component", """
        function PlaceOrderButton({ cartId }: { cartId: string }) {
          const [placed, setPlaced] = useState(false)
          useEffect(() => {
            if (placed) {
              placeOrder(cartId)
              track('order_placed')
            }
          }, [placed, cartId])
          return <button onClick={() => setPlaced(true)}>Place order</button>
        }
    """),
    ("log-filter-typing", "rerender-use-deferred-value", "rendering-usetransition-loading", "React component (it often receives 50,000 lines)", """
        function LogViewer({ lines }: { lines: LogLine[] }) {
          const [filter, setFilter] = useState('')
          const shown = lines.filter((line) => line.text.includes(filter))
          return (
            <>
              <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter" />
              <LogTable lines={shown} />
            </>
          )
        }
    """),
    ("drag-handle-pointer", "rerender-use-ref-transient-values", "rerender-defer-reads", "React component", """
        function DragHandle({ onDrop }: { onDrop: (dx: number) => void }) {
          const [startX, setStartX] = useState(0)
          const [currentX, setCurrentX] = useState(0)
          return (
            <div
              className="handle"
              onPointerDown={(e) => {
                setStartX(e.clientX)
                setCurrentX(e.clientX)
              }}
              onPointerMove={(e) => setCurrentX(e.clientX)}
              onPointerUp={() => onDrop(currentX - startX)}
            />
          )
        }
    """),
    ("order-table-row", "rerender-no-inline-components", "rendering-hoist-jsx", "React component", """
        function OrderTable({ orders, currency }: { orders: Order[]; currency: string }) {
          const Row = ({ order }: { order: Order }) => (
            <tr>
              <td>{order.number}</td>
              <td>{formatMoney(order.total, currency)}</td>
            </tr>
          )
          return (
            <table>
              <tbody>{orders.map((o) => <Row key={o.id} order={o} />)}</tbody>
            </table>
          )
        }
    """),
    # Rendering performance
    ("sync-icon-spin", "rendering-animate-svg-wrapper", "rendering-svg-precision", "React component and its CSS", """
        export function SyncIcon({ syncing }: { syncing: boolean }) {
          return (
            <svg className={syncing ? 'spin' : undefined} width="16" height="16" viewBox="0 0 16 16" aria-hidden>
              <path d="M8 1a7 7 0 1 0 7 7" stroke="currentColor" fill="none" />
            </svg>
          )
        }

        /* styles.css */
        /* .spin { animation: rotate 1s linear infinite; } */
    """),
    ("inbox-empty-illustration", "rendering-hoist-jsx", "rerender-no-inline-components", "React component", """
        function InboxList({ messages }: { messages: Message[] }) {
          const emptyIllustration = (
            <svg width="120" height="80" viewBox="0 0 120 80" aria-hidden>
              <rect x="10" y="20" width="100" height="50" rx="6" fill="#eef" />
              <path d="M10 26 L60 52 L110 26" stroke="#99c" fill="none" />
            </svg>
          )
          if (messages.length === 0) {
            return <div className="empty">{emptyIllustration}<p>No messages</p></div>
          }
          return <ul>{messages.map((m) => <MessageRow key={m.id} message={m} />)}</ul>
        }
    """),
    ("logo-mark-path", "rendering-svg-precision", "rendering-animate-svg-wrapper", "React component", """
        export function LogoMark() {
          return (
            <svg viewBox="0 0 32 32" width="32" height="32" aria-hidden>
              <path
                d="M3.218734 16.004812 C3.218734 8.937215 8.931842 3.224107 15.999439 3.224107 C23.067036 3.224107 28.780144 8.937215 28.780144 16.004812"
                fill="none"
                stroke="currentColor"
              />
            </svg>
          )
        }
    """),
    ("theme-root-saved", "rendering-hydration-no-flicker", "client-localstorage-schema", "Next.js client component (it is rendered on the server first)", """
        'use client'
        import { useEffect, useState } from 'react'

        export function ThemeRoot({ children }: { children: React.ReactNode }) {
          const [theme, setTheme] = useState<'light' | 'dark'>('light')
          useEffect(() => {
            try {
              const saved = localStorage.getItem('ui:v1:theme')
              if (saved === 'dark' || saved === 'light') setTheme(saved)
            } catch {}
          }, [])
          return <div data-theme={theme}>{children}</div>
        }
    """),
    ("generated-at-time", "rendering-hydration-suppress-warning", "rendering-hydration-no-flicker", "component rendered on the server and hydrated in the browser", """
        export function GeneratedAt() {
          return <small>Page generated at {new Date().toLocaleTimeString()}</small>
        }
    """),
    ("inbox-tab-unread", "rendering-conditional-render", "rendering-hoist-jsx", "React component", """
        function InboxTab({ unread }: { unread: number }) {
          return (
            <a href="/inbox">
              Inbox
              {unread && <span className="pill">{unread}</span>}
            </a>
          )
        }
    """),
    ("rename-form-saving", "rendering-usetransition-loading", "rerender-use-deferred-value", "React component", """
        function RenameForm({ fileId, name }: { fileId: string; name: string }) {
          const [value, setValue] = useState(name)
          const [saving, setSaving] = useState(false)
          const save = async () => {
            setSaving(true)
            await renameFile(fileId, value)
            setSaving(false)
          }
          return (
            <>
              <input value={value} onChange={(e) => setValue(e.target.value)} />
              <button onClick={save} disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
            </>
          )
        }
    """),
    ("pages-document-helpers", "rendering-script-defer-async", "bundle-defer-third-party", "Next.js pages/_document.tsx", """
        import { Html, Head, Main, NextScript } from 'next/document'

        export default function Document() {
          return (
            <Html lang="en">
              <Head>
                <script src="/scripts/date-helpers.js" />
              </Head>
              <body>
                <Main />
                <NextScript />
              </body>
            </Html>
          )
        }
    """),
    ("activity-feed-items", "rendering-content-visibility", "rerender-memo", "React component and its CSS (the feed usually holds over 2,000 entries)", """
        function ActivityFeed({ events }: { events: FeedEvent[] }) {
          return (
            <div className="feed">
              {events.map((e) => (
                <article key={e.id} className="feed-item">
                  <Avatar user={e.actor} />
                  <p>{e.summary}</p>
                </article>
              ))}
            </div>
          )
        }

        /* styles.css */
        /* .feed-item { padding: 12px; border-bottom: 1px solid #eee; } */
    """),
    # JavaScript performance
    ("discount-rate-loop", "js-cache-property-access", "js-combine-iterations", "utility", """
        export function applyDiscount(lines: CartLine[], store: Store) {
          for (let i = 0; i < lines.length; i++) {
            lines[i].total = lines[i].price * lines[i].quantity * (1 - store.settings.pricing.discountRate)
          }
        }
    """),
    ("consent-cookie-parse", "js-cache-storage", "client-localstorage-schema", "browser utility (every tracking and embed helper on the page calls it)", """
        export function hasConsent(category: string): boolean {
          const cookies = Object.fromEntries(document.cookie.split('; ').map((c) => c.split('=')))
          return cookies[`consent_${category}`] === 'yes'
        }
    """),
    ("ticket-counts-filters", "js-combine-iterations", "js-flatmap-filter", "utility", """
        export function ticketCounts(tickets: Ticket[]) {
          const open = tickets.filter((t) => t.status === 'open')
          const urgent = tickets.filter((t) => t.priority === 'urgent')
          const unassigned = tickets.filter((t) => !t.assignee)
          return { open: open.length, urgent: urgent.length, unassigned: unassigned.length }
        }
    """),
    ("tag-selection-compare", "js-length-check-first", "js-early-exit", "utility (it runs on every keystroke in the tag picker)", """
        export function selectionChanged(next: string[], previous: string[]) {
          return JSON.stringify(next.toSorted()) !== JSON.stringify(previous.toSorted())
        }
    """),
    ("first-invalid-row", "js-early-exit", "js-length-check-first", "utility", """
        export function firstInvalidRow(rows: ImportRow[]) {
          let invalid: number | null = null
          rows.forEach((row, i) => {
            if (invalid === null && (!row.sku || row.quantity < 0)) {
              invalid = i
            }
          })
          return invalid
        }
    """),
    ("mention-text-pattern", "js-hoist-regexp", "rerender-simple-expression-in-memo", "React component", """
        function MentionText({ text }: { text: string }) {
          const mention = new RegExp('@([a-z0-9_]+)', 'gi')
          return (
            <p>
              {text.split(mention).map((part, i) => (i % 2 ? <a key={i} href={`/u/${part}`}>@{part}</a> : part))}
            </p>
          )
        }
    """),
    ("cheapest-offer", "js-min-max-loop", "js-tosorted-immutable", "utility", """
        export function cheapestOffer(offers: Offer[]) {
          return offers.toSorted((a, b) => a.price - b.price)[0]
        }
    """),
    ("ranked-players-prop", "js-tosorted-immutable", "js-min-max-loop", "React component", """
        function RankedPlayers({ players }: { players: Player[] }) {
          const ranked = useMemo(() => players.sort((a, b) => b.score - a.score), [players])
          return <ol>{ranked.map((p) => <li key={p.id}>{p.name}</li>)}</ol>
        }
    """),
    ("thumbnail-urls", "js-flatmap-filter", "js-combine-iterations", "utility", """
        export function thumbnailUrls(attachments: Attachment[]) {
          return attachments
            .map((a) => (a.kind === 'image' ? a.thumbnailUrl : null))
            .filter(Boolean)
        }
    """),
    ("draft-save-handler", "js-request-idle-callback", "server-after-nonblocking", "click handler in the browser", """
        function handleSave(draft: Draft) {
          saveDraftLocally(draft)
          setStatus('saved')
          telemetry.record('draft_saved', { words: countWords(draft.body) })
          refreshRecentDocuments(draft.id)
        }
    """),
    ("contributor-avatars", "js-cache-function-results", "rerender-memo", "React component (gravatarUrl hashes the email with MD5 every time it is called, and most commits come from a handful of authors)", """
        function CommitList({ commits }: { commits: Commit[] }) {
          return (
            <ul>
              {commits.map((c) => (
                <li key={c.sha}>
                  <img src={gravatarUrl(c.authorEmail)} alt="" /> {c.message}
                </li>
              ))}
            </ul>
          )
        }
    """),
    ("tabler-sidebar-icons", "bundle-barrel-imports", "bundle-dynamic-imports", "component in a Vite + React app", """
        import { IconHome, IconInbox, IconSettings, IconLogout } from '@tabler/icons-react'

        export function Sidebar({ active }: { active: string }) {
          return (
            <nav>
              <a href="/" aria-current={active === 'home' ? 'page' : undefined}><IconHome /> Home</a>
              <a href="/inbox" aria-current={active === 'inbox' ? 'page' : undefined}><IconInbox /> Inbox</a>
              <a href="/settings" aria-current={active === 'settings' ? 'page' : undefined}><IconSettings /> Settings</a>
              <a href="/logout"><IconLogout /> Sign out</a>
            </nav>
          )
        }
    """),
    ("invoice-pdf-preview", "bundle-dynamic-imports", "bundle-conditional", "Next.js client component", """
        'use client'
        import { PdfViewer } from './pdf-viewer' // bundles a PDF rendering engine, about 400 KB

        export function InvoicePreview({ url }: { url: string }) {
          return (
            <div className="preview">
              <PdfViewer url={url} />
            </div>
          )
        }
    """),
    ("pages-app-recorder", "bundle-defer-third-party", "bundle-dynamic-imports", "Next.js pages/_app.tsx", """
        import type { AppProps } from 'next/app'
        import { SessionRecorder } from '@acme/session-recorder/react'
        import '../styles/globals.css'

        export default function App({ Component, pageProps }: AppProps) {
          return (
            <>
              <Component {...pageProps} />
              <SessionRecorder project="shop-web" />
            </>
          )
        }
    """),
    ("developer-mode-schema", "bundle-conditional", "bundle-dynamic-imports", "Next.js client component", """
        'use client'
        import { useState } from 'react'
        import { FULL_API_SCHEMA } from './api-schema' // 900 KB of JSON, only shown in developer mode

        export function AdvancedSettings() {
          const [developerMode, setDeveloperMode] = useState(false)
          return (
            <section>
              <label>
                <input type="checkbox" checked={developerMode} onChange={(e) => setDeveloperMode(e.target.checked)} />
                Developer mode
              </label>
              {developerMode ? <SchemaExplorer schema={FULL_API_SCHEMA} /> : null}
            </section>
          )
        }
    """),
    ("project-activity-wait", "server-parallel-fetching", "async-suspense-boundaries", "Next.js App Router page", """
        export default async function ProjectPage({ params }: { params: { id: string } }) {
          const project = await getProject(params.id)
          return (
            <article>
              <h1>{project.name}</h1>
              <p>{project.summary}</p>
              <ActivityTimeline />
            </article>
          )
        }

        async function ActivityTimeline() {
          const events = await getRecentActivity()
          return <ol>{events.map((e) => <li key={e.id}>{e.text}</li>)}</ol>
        }
    """),
    ("member-picker-recent", "server-dedup-props", "server-serialization", "Server Component", """
        // app/team/page.tsx (Server Component); MemberPicker is a client component
        export default async function TeamPage() {
          const members = await getMemberNames() // string[]
          return <MemberPicker members={members} recent={members.slice(0, 5)} />
        }
    """),
    ("payment-receipt-email", "server-after-nonblocking", "async-parallel", "Next.js route handler", """
        export async function POST(request: Request) {
          const { orderId } = await request.json()
          const paid = await orders.markPaid(orderId)
          await mailer.sendReceipt(paid.receipt)
          return new Response(null, { status: 204 })
        }
    """),
    ("post-metadata-lookup", "server-cache-react", "server-cache-lru", "Next.js App Router page", """
        async function getPost(slug: string) {
          return db.post.findUnique({ where: { slug } })
        }

        export async function generateMetadata({ params }: { params: { slug: string } }) {
          const post = await getPost(params.slug)
          return { title: post?.title }
        }

        export default async function PostPage({ params }: { params: { slug: string } }) {
          const post = await getPost(params.slug)
          return <PostBody post={post} />
        }
    """),
    ("cart-persist-storage", "client-localstorage-schema", "js-cache-storage", "browser module", """
        // Cart holds full product records: descriptions, image sets, stock levels, supplier ids
        export function persistCart(cart: Cart) {
          localStorage.setItem('cart', JSON.stringify(cart))
        }

        export function restoreCart(): Cart | null {
          const raw = localStorage.getItem('cart')
          return raw ? JSON.parse(raw) : null
        }
    """),
    ("invoice-pay-button", "server-serialization", "server-dedup-props", "Server Component and the client component it renders", """
        // app/invoices/[id]/page.tsx (Server Component)
        export default async function InvoicePage({ params }: { params: { id: string } }) {
          const invoice = await getInvoice(params.id) // line items, payment history, customer record
          return <PayButton invoice={invoice} />
        }

        // components/pay-button.tsx
        'use client'
        export function PayButton({ invoice }: { invoice: Invoice }) {
          return <button onClick={() => pay(invoice.id)}>Pay {invoice.totalLabel}</button>
        }
    """),
    ("request-context-object", "server-no-shared-module-state", "server-hoist-static-io", "server module (the root layout calls setRequestContext() on every request; Server Components read requestContext while rendering)", """
        export const requestContext: { userId?: string; locale?: string } = {}

        export function setRequestContext(userId: string, locale: string) {
          requestContext.userId = userId
          requestContext.locale = locale
        }
    """),
    # Advanced patterns
    ("app-sdk-setup", "advanced-init-once", "rerender-move-effect-to-event", "React root component", """
        function App() {
          useEffect(() => {
            configureSdk({ region: 'eu' })
            restoreSession()
          }, [])
          return <Router />
        }
    """),
    ("presence-join-event", "advanced-effect-event-deps", "rerender-dependencies", "React component", """
        import { useEffect, useEffectEvent } from 'react'

        function PresenceIndicator({ docId, onJoin }: { docId: string; onJoin: (count: number) => void }) {
          const handleJoin = useEffectEvent(onJoin)
          useEffect(() => {
            const channel = presence.join(docId)
            channel.on('count', handleJoin)
            return () => channel.leave()
          }, [docId, handleJoin])
          return null
        }
    """),
]


def options(case_id: str, answer: str, wrong: str, ids: list[str]) -> str:
    """The case's five choices: its answer, its recorded wrong answer and three other rule
    ids, picked and ordered by a hash of the case id, one per line."""
    others = sorted(ids, key=lambda rule: sha256(f"{case_id}:{rule}".encode()).hexdigest())
    picked = [answer, wrong] + [rule for rule in others if rule not in (answer, wrong)][:3]
    picked.sort(key=lambda rule: sha256(f"{case_id}:order:{rule}".encode()).hexdigest())
    return "\n".join(f"- {rule}" for rule in picked)


def main() -> None:
    listed = SKILL.read_text()
    ids = [rule for rule in re.findall(r"^- `([a-z0-9-]+)`", listed, re.M) if rule not in NEVER]
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    for n, (case_id, answer, wrong, where, code) in enumerate(CASES):
        assert answer in ids and f"`{wrong}`" in listed, case_id
        prompt = ASK[n % len(ASK)].format(
            where=where, code=textwrap.dedent(code).strip("\n"), options=options(case_id, answer, wrong, ids)
        )
        (OUT / f"{case_id}.json").write_text(
            json.dumps({"prompt": prompt, "answer": answer, "wrong": wrong}, indent=2, ensure_ascii=False) + "\n"
        )
    print(f"{len(CASES)} Vercel cases written to {OUT}")


if __name__ == "__main__":
    main()
