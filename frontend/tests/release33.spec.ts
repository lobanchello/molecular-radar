import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'

async function verifyLayout(page: Page) {
  for (const width of [360, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: 900 })
    for (const zoom of [.8, 1, 1.25]) {
      const layout = await page.evaluate(async scale => {
        document.documentElement.style.zoom = String(scale)
        await new Promise(resolve => requestAnimationFrame(resolve))
        const root = document.documentElement
        return { width: root.clientWidth, content: root.scrollWidth }
      }, zoom)
      expect(layout.content, `horizontal overflow at ${width}px, ${Math.round(zoom * 100)}%`).toBeLessThanOrEqual(layout.width + 2)
    }
  }
  await page.evaluate(() => { document.documentElement.style.zoom = '' })
  await page.setViewportSize({ width: 1440, height: 900 })
}

test('published evidence, target cohort, forecasts, XLSX and Exact Replay', async ({page, request}) => {
  const uiErrors: string[] = []
  page.on('pageerror', error => uiErrors.push(error.message))
  const username = 'radar_e2e_' + Date.now()
  const password = 'Synthetic acceptance secret 33!'
  const registered = await request.post('/api/v1/auth/register', { data: {username, password, role: 'researcher'} })
  expect(registered.status()).toBe(201)
  await page.goto('/login')
  await page.getByLabel('Имя пользователя').fill(username)
  await page.getByLabel('Пароль').fill(password)
  await page.getByRole('button', {name: 'Войти', exact: true}).click()
  await expect(page).toHaveURL(/\/account$/)

  await page.goto('/search')
  await page.getByLabel('Поиск заболевания').fill('Synthetic browser')
  await page.getByRole('combobox', {name: /^Заболевание/}).selectOption({ label: 'Synthetic browser condition' })
  await page.getByLabel('Начало периода').fill('2024-01-01')
  await expect(page.getByRole('button', {name: 'Запустить мониторинг'})).toBeEnabled()
  await verifyLayout(page)
  await page.getByRole('button', {name: 'Запустить мониторинг'}).click()
  const release = page.getByRole('link', {name: 'Открыть выпуск'})
  await expect(release).toBeVisible({timeout: 30_000})
  const runUrl = page.url()
  await verifyLayout(page)
  await release.click()
  await expect(page.getByRole('link', {name: 'Досье и рекомендации выпуска'})).toBeVisible()
  await verifyLayout(page)
  await page.getByRole('link', {name: 'Досье и рекомендации выпуска'}).click()
  await page.getByRole('link', {name: 'Test candidate', exact: true}).click()
  await expect(page.getByRole('heading', {name: 'Опубликованные первичные конечные точки'})).toBeVisible()
  await expect(page.getByRole('cell', {name: '-42.5 ng/dL', exact: true})).toBeVisible()
  await verifyLayout(page)
  await page.getByRole('link', {name: 'Экономическая модель →'}).click()
  await page.getByRole('button', {name: 'Подготовить целевую когорту'}).click()
  await expect(page.getByLabel('Возраст от, лет')).toHaveValue('18')
  await expect(page.getByLabel('Оценка численности, чел.')).toHaveValue('')
  await page.getByRole('button', {name: 'Сохранить когорту'}).click()

  const model = page.locator('#market-parameters')
  const entries = [
    ['Исходная популяция', '1000'], ['Доля подходящих пациентов', '100'], ['Доля имеющих доступ', '60'],
    ['Доля проникновения', '20'], ['Ежемесячное выбытие', '5'], ['Год запуска', '2028'],
    ['Месяц запуска', '2'], ['Суточная дозировка', '2'], ['Количество вещества в упаковке', '60'],
    ['Единица дозировки и упаковки', 'mg'], ['Чистая цена упаковки', '1000'],
  ]
  for (const [label, value] of entries) {
    await model.locator('.fields').first().getByLabel(new RegExp('^' + label)).fill(value)
  }
  await model.getByLabel('Доказательный расчёт').check()
  await expect(model.getByText(/Требуется подтверждение/)).toBeVisible()
  await model.getByLabel('Прогнозные сценарии').check()
  await model.getByRole('button', {name: 'Предложить диапазоны'}).click()
  await model.getByRole('button', {name: 'Оформить введённые значения как допущения'}).click()
  await model.getByLabel(/Я проверил параметры/).check()
  await model.getByRole('button', {name: 'Сформировать и сохранить 3 сценария'}).click()
  await expect(page.getByRole('heading', {name: 'Чувствительность базового сценария'})).toBeVisible()
  for (const kind of ['Пессимистичный', 'Базовый', 'Оптимистичный']) {
    await expect(page.getByRole('columnheader', {name: kind})).toBeVisible()
  }
  await verifyLayout(page)
  const download = page.waitForEvent('download')
  await page.getByRole('button', {name: 'Скачать Excel', exact: true}).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.xlsx$/)
  const path = await file.path()
  expect((await readFile(path)).subarray(0, 2).toString()).toBe('PK')

  await page.goto(runUrl)
  const replayRequest = page.waitForResponse(response => response.url().endsWith('/repeat') && response.request().method() === 'POST')
  await page.getByRole('button', {name: 'Воспроизвести срез'}).click()
  const acceptedReplay = await replayRequest
  expect(acceptedReplay.status()).toBe(202)
  const replay = await acceptedReplay.json()
  await expect(page).toHaveURL(new RegExp(`/runs/${replay.id}$`))
  await expect(page.getByRole('link', {name: 'Открыть выпуск'})).toBeVisible({timeout: 30_000})
  expect(uiErrors).toEqual([])
})
