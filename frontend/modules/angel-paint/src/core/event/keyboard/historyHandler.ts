import { paintBoard } from '@/core/paintBoard'

/**
 * History operations handler
 * Handles undo and redo operations
 */
export class HistoryHandler {
  /**
   * Undo last action
   */
  undoAction() {
    if (paintBoard?.history) {
      paintBoard.history.undo()
    }
  }

  /**
   * Redo next action
   */
  redoAction() {
    if (paintBoard?.history) {
      paintBoard.history.redo()
    }
  }
}
