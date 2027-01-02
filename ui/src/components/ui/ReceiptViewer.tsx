import { t } from "../../i18n/messages"
import { useLayoutEffect, useRef, useState, type KeyboardEvent, type SyntheticEvent } from "react"
import { Dialog as DialogPrimitive } from "radix-ui"
import { CaretLeftIcon } from "@phosphor-icons/react/CaretLeft"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { DownloadSimpleIcon } from "@phosphor-icons/react/DownloadSimple"
import { FilePdfIcon } from "@phosphor-icons/react/FilePdf"
import { ImageIcon } from "@phosphor-icons/react/Image"
import { MagnifyingGlassMinusIcon } from "@phosphor-icons/react/MagnifyingGlassMinus"
import { MagnifyingGlassPlusIcon } from "@phosphor-icons/react/MagnifyingGlassPlus"
import { XIcon } from "@phosphor-icons/react/X"
import clsx from "clsx"
import { formatFileSize } from "../../app/format"
import { Button, IconButton } from "./Button"
import { useBottomLayer, useIsDesktop } from "./layout-state"
import { downloadFile, type ReceiptFile } from "./receipt-file"
import { useSheetDrag } from "./sheet-drag"
import s from "./kit.module.css"

const ZOOM_STEP = 1.25
const MAX_SCALE = 8

type Zoom = { mode: "fit" } | { mode: "scale"; scale: number; width: number }

export function ReceiptViewer({
  files,
  index,
  onIndexChange,
  open,
  onOpenChange,
}: {
  files: ReceiptFile[]
  index: number
  onIndexChange: (index: number) => void
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const isDesktop = useIsDesktop()
  useBottomLayer(open && !isDesktop)
  const { ref: dragRef, overlayRef, handleProps: dragHandleProps, beforeClose } = useSheetDrag(!isDesktop, () => onOpenChange(false))
  const [zoom, setZoom] = useState<Zoom>({ mode: "fit" })
  const [natural, setNatural] = useState<{ width: number; height: number } | null>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const [broken, setBroken] = useState<number | null>(null)
  const [opener, setOpener] = useState(() => ({ open, element: open ? document.activeElement : null }))
  if (opener.open !== open) setOpener({ open, element: open ? document.activeElement : opener.element })
  const centre = useRef<{ x: number; y: number } | null>(null)
  useLayoutEffect(() => {
    const stage = stageRef.current
    if (!stage || !centre.current) return
    stage.scrollLeft = centre.current.x * stage.scrollWidth - stage.clientWidth / 2
    stage.scrollTop = centre.current.y * stage.scrollHeight - stage.clientHeight / 2
    centre.current = null
  }, [zoom])
  const file = files[index] ?? files[0]
  if (!file) return null
  const showsImage = !file.pdf && broken !== file.id

  const show = (next: number) => {
    setZoom({ mode: "fit" })
    setNatural(null)
    onIndexChange((next + files.length) % files.length)
  }
  const fitScale = () => {
    const stage = stageRef.current
    if (!natural || !stage) return 1
    return Math.min((stage.clientWidth - 24) / natural.width, (stage.clientHeight - 24) / natural.height, 1)
  }
  const zoomBy = (factor: number) => {
    if (!natural) return
    const stage = stageRef.current
    centre.current = stage
      ? {
          x: (stage.scrollLeft + stage.clientWidth / 2) / stage.scrollWidth,
          y: (stage.scrollTop + stage.clientHeight / 2) / stage.scrollHeight,
        }
      : null
    const current = zoom.mode === "fit" ? fitScale() : zoom.scale
    const scale = Math.min(Math.max(current * factor, fitScale() / 2), MAX_SCALE)
    setZoom({ mode: "scale", scale, width: Math.round(natural.width * scale) })
  }
  const onImageLoad = (event: SyntheticEvent<HTMLImageElement>) => {
    const image = event.currentTarget
    setNatural({ width: image.naturalWidth, height: image.naturalHeight })
  }
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (files.length < 2) return
    if (event.key === "ArrowLeft") show(index - 1)
    else if (event.key === "ArrowRight") show(index + 1)
  }

  const pager =
    files.length > 1 ? (
      <>
        <IconButton icon={CaretLeftIcon} label={t("Previous file")} onClick={() => show(index - 1)} />
        <span className={clsx(s.muted, s.tab)}>{t("{value} of {length}", { value: index + 1, length: files.length })}</span>
        <IconButton icon={CaretRightIcon} label={t("Next file")} onClick={() => show(index + 1)} />
      </>
    ) : null
  const zoomTools = showsImage ? (
    <>
      <IconButton icon={MagnifyingGlassMinusIcon} label={t("Zoom out")} onClick={() => zoomBy(1 / ZOOM_STEP)} />
      <Button variant="ghost" aria-pressed={zoom.mode === "fit"} onClick={() => setZoom({ mode: "fit" })}>{t("Fit")}</Button>
      <IconButton icon={MagnifyingGlassPlusIcon} label={t("Zoom in")} onClick={() => zoomBy(ZOOM_STEP)} />
    </>
  ) : null
  const download = <IconButton icon={DownloadSimpleIcon} label={t("Download")} onClick={() => downloadFile(file)} />
  const tools = isDesktop ? (
    <>
      {pager}
      {pager ? <span className={s.vwDiv} /> : null}
      {zoomTools}
      {download}
    </>
  ) : (
    <div className={s.vwTools}>
      <span>{pager}</span>
      <span>{zoomTools}</span>
      <span>{download}</span>
    </div>
  )

  return (
    <DialogPrimitive.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          beforeClose()
          setZoom({ mode: "fit" })
        }
        onOpenChange(next)
      }}
    >
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay ref={overlayRef} className={s.scrim} />
        <DialogPrimitive.Content
          ref={dragRef}
          onClickCapture={beforeClose}
          aria-describedby={undefined}
          className={clsx(s.floatLayer, s.viewer)}
          onKeyDown={onKeyDown}
          onOpenAutoFocus={(event) => {
            event.preventDefault()
            const content = event.currentTarget as HTMLElement
            content.focus()
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            if (opener.element instanceof HTMLElement) opener.element.focus()
          }}
        >
          <div className={s.vwBar} {...dragHandleProps} style={isDesktop ? undefined : { touchAction: "none" }}>
            {file.pdf ? <FilePdfIcon aria-hidden="true" className={s.faint} /> : <ImageIcon aria-hidden="true" className={s.faint} />}
            <DialogPrimitive.Title className={s.vwName}>{file.name}</DialogPrimitive.Title>
            <span className={s.sz}>{formatFileSize(file.sizeBytes)}</span>
            <span className={s.sp} />
            {isDesktop ? tools : null}
            <DialogPrimitive.Close asChild>
              <IconButton icon={XIcon} label={t("Close")} tooltip={false} />
            </DialogPrimitive.Close>
          </div>
          <div ref={stageRef} className={s.vwStage}>
            {file.pdf ? (
              <iframe key={file.id} src={file.fileUrl} title={file.name} />
            ) : !showsImage ? (
              <span className={s.rprevIcon}>
                <ImageIcon aria-hidden="true" />
              </span>
            ) : zoom.mode === "fit" ? (
              <img key={file.id} src={file.fileUrl} alt={file.name} onLoad={onImageLoad} onError={() => setBroken(file.id)} />
            ) : (
              <div className={s.vwZoom}>
                <img
                  key={file.id}
                  src={file.fileUrl}
                  alt={file.name}
                  style={{ width: zoom.width }}
                  onLoad={onImageLoad}
                  onError={() => setBroken(file.id)}
                />
              </div>
            )}
          </div>
          {isDesktop ? null : tools}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}
