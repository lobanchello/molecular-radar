import { computed, ref, watch } from 'vue'
import { currentUser } from './client'

const maxBytes = 3 * 1024 * 1024
const maxStoredLength = 256 * 1024
const maxDimension = 4096
const avatarSize = 192
const storagePrefix = 'radar:avatar:'
const storedAvatar = ref('')
const userId = computed(() => currentUser.value?.id)
export const avatarUrl = computed(() => storedAvatar.value)

function safeAvatar(value: string | null) {
  return value && value.length <= maxStoredLength && /^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(value) ? value : ''
}

watch(userId, id => {
  storedAvatar.value = ''
  if (!id) return
  try { storedAvatar.value = safeAvatar(localStorage.getItem(storagePrefix + id)) }
  catch { /* The initials fallback is available if browser storage is disabled. */ }
}, { immediate: true, flush: 'sync' })

if (typeof window !== 'undefined') {
  window.addEventListener('storage', event => {
    if (userId.value && event.key === storagePrefix + userId.value) {
      storedAvatar.value = safeAvatar(event.newValue)
    }
  })
}

function pngDimensions(data: DataView) {
  if (data.byteLength < 24 || data.getUint32(0) !== 0x89504e47 ||
      data.getUint32(4) !== 0x0d0a1a0a || data.getUint32(8) !== 13 ||
      data.getUint32(12) !== 0x49484452) return
  return { width: data.getUint32(16), height: data.getUint32(20), type: 'image/png' }
}

const jpegFrames = new Set([0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf])
function jpegDimensions(data: DataView) {
  if (data.byteLength < 4 || data.getUint16(0) !== 0xffd8) return
  let index = 2
  while (index < data.byteLength && data.getUint8(index) === 0xff) {
    while (index < data.byteLength && data.getUint8(index) === 0xff) index++
    if (index + 3 > data.byteLength) return
    const marker = data.getUint8(index++)
    if (marker === 0xda || marker === 0xd9) return
    const length = data.getUint16(index)
    if (length < 2 || index + length > data.byteLength) return
    if (jpegFrames.has(marker) && length >= 7) {
      return { width: data.getUint16(index + 5), height: data.getUint16(index + 3), type: 'image/jpeg' }
    }
    index += length
  }
}

function persist(id: string, value: string) {
  if (id !== userId.value) throw new Error('Сеанс изменился. Войдите снова.')
  try {
    const key = storagePrefix + id
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
  } catch {
    throw new Error('Браузер не смог сохранить настройку аватара.')
  }
  storedAvatar.value = value
}

export async function updateAvatar(file: File) {
  const id = userId.value
  if (!id) return
  if (!file.size || file.size > maxBytes) throw new Error('Выберите изображение размером до 3 МБ.')

  const data = await file.arrayBuffer()
  const header = new DataView(data)
  const info = pngDimensions(header) ?? jpegDimensions(header)
  if (!info) throw new Error('Поддерживаются только изображения PNG и JPEG.')
  if (!info.width || !info.height || info.width > maxDimension || info.height > maxDimension) {
    throw new Error('Размер изображения не должен превышать 4096 × 4096 пикселей.')
  }

  let image: ImageBitmap
  try { image = await createImageBitmap(new Blob([data], { type: info.type })) }
  catch { throw new Error('Не удалось открыть это изображение.') }

  try {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = avatarSize
    const context = canvas.getContext('2d')
    if (!context) throw new Error('Браузер не смог обработать изображение.')
    const size = Math.min(image.width, image.height)
    context.drawImage(image, (image.width - size) / 2, (image.height - size) / 2,
      size, size, 0, 0, avatarSize, avatarSize)
    const value = safeAvatar(canvas.toDataURL('image/png'))
    if (!value) throw new Error('Браузер не смог обработать изображение.')
    persist(id, value)
  } finally {
    image.close()
  }
}

export function resetAvatar() {
  if (userId.value) persist(userId.value, '')
}
