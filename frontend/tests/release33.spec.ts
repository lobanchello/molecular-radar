import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { runStatuses, sourceStatuses } from '../src/api/labels'

test('terminal run labels are independent of evidence coverage', () => {
  expect(runStatuses.completed).toBe('Поиск завершён')
  expect(runStatuses.partial).toBe(runStatuses.completed)
  expect(sourceStatuses.completed).toBe('Завершён')
  expect(sourceStatuses.partial).toBe('Частично')
  expect(runStatuses.failed).toBe('Ошибка выполнения')
})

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
  await page.getByLabel('Начало периода').fill('01.01.2024')
  await expect(page.getByRole('button', {name: 'Запустить мониторинг'})).toBeEnabled()
  await verifyLayout(page)
  await page.getByRole('button', {name: 'Запустить мониторинг'}).click()
  const release = page.getByRole('link', {name: 'Открыть выпуск'})
  await expect(release).toBeVisible({timeout: 30_000})
  await expect(page.locator('.badge[role="status"]').filter({hasText: 'Поиск завершён'})).toBeVisible()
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
  const dossierUrl = page.url()
  await expect(page.getByRole('heading', {name: 'Научно-исследовательская рекомендация'})).toBeVisible()
  await expect(page.getByRole('heading', {name: 'Коммерческая рекомендация'})).toBeVisible()
  await page.goto(dossierUrl + '/review')
  await page.getByRole('button', {name: 'Добавить утверждение'}).click()
  const claimForm = page.locator('.review-form')
  await claimForm.getByLabel('Поле досье').selectOption({ label: 'Наличие контрольной группы' })
  await claimForm.getByLabel('Значение').selectOption({ label: 'Нет' })
  await claimForm.getByLabel('Причина изменения').fill('Синтетическая проверка логического значения')
  const claimResponse = page.waitForResponse(response => response.url().endsWith('/claims') && response.request().method() === 'POST')
  await claimForm.getByRole('button', {name: 'Сохранить', exact: true}).click()
  const savedClaim = await claimResponse
  expect(savedClaim.status()).toBe(201)
  expect((await savedClaim.json()).value).toBe(false)
  await expect(page.getByRole('row', {name: /Наличие контрольной группы/})).toContainText('Нет')
  await expect(page.getByText('Значение (JSON)', {exact: true})).toHaveCount(0)
  await page.getByRole('button', {name: 'Журнал', exact: true}).click()
  await expect(page.getByText('Синтетическая проверка логического значения')).toBeVisible()
  await page.goto(dossierUrl)
  await page.getByRole('link', {name: 'Экономическая модель →'}).click()
  await page.getByRole('button', {name: 'Подготовить целевую когорту'}).click()
  await expect(page.getByLabel('Возраст от, лет')).toHaveValue('18')
  await expect(page.getByLabel('Оценка численности, чел.')).toHaveValue('')
  await page.getByRole('button', {name: 'Сохранить когорту'}).click()

  await page.getByRole('button', {name: 'Далее', exact: true}).click()
  const model = page.locator('#market-parameters')
  const marketNavigation = page.getByRole('navigation', {name: 'Переход между этапами'})
  const entries = [
    ['Исходная популяция', '1000'], ['Доля подходящих пациентов', '100'], ['Доля имеющих доступ', '60'],
    ['Доля проникновения', '20'], ['Ежемесячное выбытие', '5'], ['Год запуска', '2028'],
    ['Месяц запуска', '2'], ['Суточная дозировка', '2'], ['Количество вещества в упаковке', '60'],
    ['Единица дозировки и упаковки', 'mg'], ['Чистая цена упаковки', '1000'],
  ]
  for (const [label, value] of entries.slice(0, 5)) {
    await model.locator('.fields').first().getByLabel(new RegExp('^' + label)).fill(value)
  }
  await model.getByLabel(/^Доля имеющих доступ/).fill('130')
  await page.getByRole('button', {name: 'Далее', exact: true}).click()
  await expect(page.getByRole('alert')).toContainText('Укажите долю от 0 до 100%.')
  await model.getByLabel(/^Доля имеющих доступ/).fill('60')
  await page.getByRole('button', {name: 'Далее', exact: true}).click()
  for (const [label, value] of entries.slice(5)) {
    await model.locator('.fields').first().getByLabel(new RegExp('^' + label)).fill(value)
  }
  await marketNavigation.getByRole('button', {name: 'Назад', exact: true}).click()
  await expect(model.getByLabel(/^Исходная популяция/)).toHaveValue('1000')
  await page.getByRole('button', {name: 'Далее', exact: true}).click()
  await expect(model.getByLabel(/^Суточная дозировка/)).toHaveValue('2')
  await page.getByRole('button', {name: 'Далее', exact: true}).click()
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

  const marketUrl = page.url()
  await page.goto(dossierUrl)
  await expect(page.getByText(/Требует пересмотра/)).toBeVisible()
  await page.getByRole('button', {name: 'Пересмотреть рекомендацию'}).click()
  await page.getByLabel('Причина пересмотра').fill('Проверка по сохранённому базовому сценарию')
  const revisionResponse = page.waitForResponse(response => response.url().endsWith('/recommendations/revisions'))
  await page.getByRole('button', {name: 'Сохранить версию', exact: true}).click()
  const revision = await revisionResponse
  expect(revision.status()).toBe(201)
  const assessment = await revision.json()
  expect(assessment.assessment.version).toBe(2)
  expect(assessment.assessment.scenario_kind).toBe('base')
  await expect(page.getByText('Проверка по сохранённому базовому сценарию')).toBeVisible()

  const ownerLogin = await request.post('/api/v1/auth/login', {form: {username, password}})
  expect(ownerLogin.status()).toBe(200)
  const ownerHeaders = {Authorization: 'Bearer ' + (await ownerLogin.json()).access_token}
  const dossierId = dossierUrl.split('/').at(-1)
  const latestDossier = await request.get(`/api/v1/dossiers/${dossierId}`, {headers: ownerHeaders})
  const dossier = await latestDossier.json()
  const draft = {
    dossier_id: dossierId,
    expected_recommendation_id: assessment.assessment.supersedes_id,
    expected_cohort_id: dossier.cohort_id,
    market_scenario_id: assessment.market_scenario_id,
    reason: 'Повтор с устаревшей версией',
  }
  expect((await request.post('/api/v1/recommendations/revisions', {headers: ownerHeaders, data: draft})).status()).toBe(409)
  const outsider = username + '_other'
  expect((await request.post('/api/v1/auth/register', {data: {username: outsider, password, role: 'researcher'}})).status()).toBe(201)
  const outsiderLogin = await request.post('/api/v1/auth/login', {form: {username: outsider, password}})
  expect(outsiderLogin.status()).toBe(200)
  const foreign = await request.post('/api/v1/recommendations/revisions', {
    headers: {Authorization: 'Bearer ' + (await outsiderLogin.json()).access_token}, data: draft,
  })
  expect([403, 404]).toContain(foreign.status())

  await page.goto(marketUrl)
  await marketNavigation.getByRole('button', {name: 'Назад', exact: true}).click()
  await model.getByLabel('Причина изменения').fill('Новая версия с теми же входами')
  await model.getByRole('button', {name: 'Оформить введённые значения как допущения'}).click()
  await model.getByLabel(/Я проверил параметры/).check()
  const scenarioResponse = page.waitForResponse(response => /\/market\/scenarios\/[^/]+$/.test(response.url()) && response.request().method() === 'PATCH')
  await model.getByRole('button', {name: 'Сохранить новую версию'}).click()
  expect((await scenarioResponse).status()).toBe(201)
  await expect(page.getByRole('heading', {name: 'Результаты расчёта'})).toBeVisible()
  await page.goto(dossierUrl)
  await expect(page.getByText(/Требует пересмотра/)).toBeVisible()
  await expect(page.getByText('Проверка по сохранённому базовому сценарию')).toBeVisible()
  await page.getByRole('button', {name: 'История', exact: true}).click()
  await expect(page.locator('.recommendation-panel summary').filter({ hasText: /^Версия 1 ·/ })).toBeVisible()

  await page.getByRole('link', {name: 'Руководство пользователя', exact: true}).click()
  await expect(page.getByRole('heading', {name: 'Руководство пользователя'})).toBeVisible()
  await page.getByRole('link', {name: 'Демонстрационный пример', exact: true}).click()
  await expect(page).toHaveURL(/#example$/)
  await verifyLayout(page)
  await page.setViewportSize({width: 360, height: 900})
  const contents = page.getByRole('button', {name: 'Оглавление', exact: true})
  await expect(contents).toHaveAttribute('aria-expanded', 'false')
  await contents.click()
  await expect(page.getByRole('link', {name: 'Качество и исправление ошибок'})).toBeVisible()
  await page.setViewportSize({width: 1440, height: 900})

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
