import { t } from "../../i18n/messages"
import { useEffect, useRef, type ReactNode } from "react"
import { closestCenter, DndContext, KeyboardSensor, PointerSensor, useSensor, useSensors, type DndContextProps, type DragEndEvent } from "@dnd-kit/core"
import { arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import { DotsSixVerticalIcon } from "@phosphor-icons/react/DotsSixVertical"
import clsx from "clsx"
import { List } from "./LedgerRow"
import { ContextMenu } from "./Menu"
import { columnStyle, rowProps, type RowProps } from "./row-layout"
import s from "./kit.module.css"

const SORTABLE_ACCESSIBILITY: DndContextProps["accessibility"] = {
  screenReaderInstructions: {
    draggable: t("Press Space to pick up the item. Use the arrow keys to move it. Press Space to drop it or Escape to cancel."),
  },
  announcements: {
    onDragStart: ({ active }) => t("Picked up item {id}.", { id: active.id }),
    onDragOver: ({ active, over }) => over
      ? t("Item {id} moved over item {target}.", { id: active.id, target: over.id })
      : t("Item {id} moved outside the list.", { id: active.id }),
    onDragEnd: ({ active, over }) => over
      ? t("Item {id} dropped over item {target}.", { id: active.id, target: over.id })
      : t("Item {id} dropped.", { id: active.id }),
    onDragCancel: () => t("Reordering canceled."),
  },
}

export function SortableList({
  ids,
  onReorder,
  label,
  children,
}: {
  ids: number[]
  onReorder: (ids: number[]) => void
  label: string
  children: ReactNode
}) {
  const moved = useRef<number | null>(null)
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates })
  )
  useEffect(() => {
    if (moved.current === null) return
    const id = moved.current
    moved.current = null
    requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-sort-id="${id}"]`)?.focus())
  }, [ids])
  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return
    const from = ids.indexOf(Number(active.id))
    const to = ids.indexOf(Number(over.id))
    if (from === -1 || to === -1) return
    moved.current = Number(active.id)
    onReorder(arrayMove(ids, from, to))
  }
  return (
    <DndContext accessibility={SORTABLE_ACCESSIBILITY} sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
      <SortableContext items={ids} strategy={verticalListSortingStrategy}>
        <List label={label}>{children}</List>
      </SortableContext>
    </DndContext>
  )
}

export function SortableRow({
  id,
  disabled = false,
  contextMenu,
  children,
  ...props
}: Omit<RowProps, "dim"> & {
  id: number
  label: string
  disabled?: boolean
  contextMenu?: ReactNode
}) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({
    id,
    disabled,
    animateLayoutChanges: () => false,
    transition: { duration: 200, easing: "var(--ease-out)" },
  })
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches
  const row = (
    <div
      ref={setNodeRef}
      className={clsx(s.row, isDragging && s.rowDragging)}
      style={{ ...columnStyle(props), transform: CSS.Transform.toString(transform), transition: reducedMotion ? undefined : transition }}
      {...rowProps(props)}
    >
      <button
        ref={setActivatorNodeRef}
        type="button"
        className={s.grip}
        aria-label={t("Reorder {label}", { label: props.label })}
        data-sort-id={id}
        {...attributes}
        {...listeners}
      >
        <DotsSixVerticalIcon aria-hidden="true" />
      </button>
      {children}
    </div>
  )
  return contextMenu ? <ContextMenu items={contextMenu}>{row}</ContextMenu> : row
}
