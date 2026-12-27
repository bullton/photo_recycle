"""Custom QStyledItemDelegate rendering photo cards with quality score, defect tags, and status."""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from photo_recycle.models.types import PhotoRecord, ReviewStatus
from photo_recycle.ui.photo_model import PhotoRecordRole, ThumbnailRole

CARD_WIDTH = 224
CARD_HEIGHT = 256
CARD_THUMB_WIDTH = CARD_WIDTH - 22
CARD_THUMB_HEIGHT = 168


class PhotoCardDelegate(QStyledItemDelegate):
    """Paints compact, high-contrast triage cards in the virtualized grid."""

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        return QSize(CARD_WIDTH, CARD_HEIGHT)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        rec: PhotoRecord | None = index.data(PhotoRecordRole)
        if rec is None:
            return
        pixmap: QPixmap | None = index.data(ThumbnailRole)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        card = option.rect.adjusted(5, 5, -5, -5)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)

        # Card background & border
        bg = QColor("#1D354D") if is_selected else QColor("#28282B")
        if is_selected:
            border_color = QColor("#3BA4FF")
            border_w = 2.5
        elif rec.review_status == ReviewStatus.REJECT:
            border_color = QColor("#E04343")
            border_w = 2.0
        elif rec.review_status == ReviewStatus.KEEP:
            border_color = QColor("#35A85B")
            border_w = 1.5
        else:
            border_color = QColor("#3A3A40")
            border_w = 1.0

        painter.setBrush(bg)
        painter.setPen(QPen(border_color, border_w))
        painter.drawRoundedRect(card, 7, 7)

        if is_selected and rec.review_status in (ReviewStatus.REJECT, ReviewStatus.KEEP):
            inner_col = QColor("#E04343") if rec.review_status == ReviewStatus.REJECT else QColor("#35A85B")
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(inner_col, 1.5))
            painter.drawRoundedRect(card.adjusted(3, 3, -3, -3), 5, 5)

        # Thumbnail viewport
        thumb_box = QRect(card.left() + 6, card.top() + 6, card.width() - 12, CARD_THUMB_HEIGHT)
        painter.fillRect(thumb_box, QColor("#161618"))

        f_name = QFont(option.font)
        f_name.setPixelSize(12)

        if pixmap is not None and not pixmap.isNull():
            dpr = pixmap.devicePixelRatio() or 1.0
            logical_w = int(round(pixmap.width() / dpr))
            logical_h = int(round(pixmap.height() / dpr))
            if logical_w <= thumb_box.width() + 1 and logical_h <= thumb_box.height() + 1:
                draw_pm = pixmap
                draw_w, draw_h = logical_w, logical_h
            else:
                draw_pm = pixmap.scaled(
                    thumb_box.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                draw_w, draw_h = draw_pm.width(), draw_pm.height()
            x = thumb_box.left() + (thumb_box.width() - draw_w) // 2
            y = thumb_box.top() + (thumb_box.height() - draw_h) // 2
            painter.drawPixmap(x, y, draw_pm)
        else:
            painter.setFont(f_name)
            painter.setPen(QColor("#6E6E74"))
            painter.drawText(thumb_box, Qt.AlignmentFlag.AlignCenter, "加载中…")

        # Reject red wash overlay
        if rec.review_status == ReviewStatus.REJECT:
            painter.fillRect(thumb_box, QColor(185, 35, 35, 65))

        # Top-left quality score badge
        if rec.quality_score >= 60:
            q_color = QColor("#1E7A40")
        elif rec.quality_score >= 35:
            q_color = QColor("#A66F17")
        else:
            q_color = QColor("#B32B2B")
        q_rect = QRect(thumb_box.left() + 5, thumb_box.top() + 5, 40, 20)
        painter.setBrush(q_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(q_rect, 4, 4)
        painter.setPen(QColor("#FFFFFF"))
        f_bold = QFont(option.font)
        f_bold.setPixelSize(11)
        f_bold.setBold(True)
        painter.setFont(f_bold)
        painter.drawText(q_rect, Qt.AlignmentFlag.AlignCenter, f"{rec.quality_score:.0f}")

        # Top-right format badge (e.g. CR3+JPG+XMP)
        badge_text = rec.format_badge
        f_small = QFont(option.font)
        f_small.setPixelSize(10)
        painter.setFont(f_small)
        fm = painter.fontMetrics()
        bw = min(thumb_box.width() - 55, fm.horizontalAdvance(badge_text) + 12)
        b_rect = QRect(thumb_box.right() - bw - 4, thumb_box.top() + 5, bw, 20)
        painter.setBrush(QColor(20, 20, 24, 200))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(b_rect, 4, 4)
        painter.setPen(QColor("#D8D8DF"))
        painter.drawText(b_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        # Crisp blue checkmark pill when selected so multi-selection stays obvious on any status
        if is_selected:
            chk_rect = QRect(q_rect.right() + 4, thumb_box.top() + 5, 20, 20)
            if chk_rect.right() < b_rect.left() - 2:
                painter.setBrush(QColor("#2F96E8"))
                painter.setPen(QPen(QColor("#FFFFFF"), 1.0))
                painter.drawEllipse(chk_rect)
                painter.setFont(f_bold)
                painter.drawText(chk_rect, Qt.AlignmentFlag.AlignCenter, "✓")

        # Bottom-left status stamp or burst best badge
        if rec.review_status == ReviewStatus.REJECT:
            s_rect = QRect(thumb_box.left() + 5, thumb_box.bottom() - 24, 52, 20)
            painter.setBrush(QColor("#D93030"))
            painter.drawRoundedRect(s_rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(f_bold)
            painter.drawText(s_rect, Qt.AlignmentFlag.AlignCenter, "待删")
        elif rec.review_status == ReviewStatus.KEEP:
            s_rect = QRect(thumb_box.left() + 5, thumb_box.bottom() - 24, 52, 20)
            painter.setBrush(QColor("#248A49"))
            painter.drawRoundedRect(s_rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(f_bold)
            painter.drawText(s_rect, Qt.AlignmentFlag.AlignCenter, "保留")
        elif rec.is_burst_best:
            s_rect = QRect(thumb_box.left() + 5, thumb_box.bottom() - 24, 62, 20)
            painter.setBrush(QColor("#9E6F12"))
            painter.drawRoundedRect(s_rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            painter.setFont(f_bold)
            painter.drawText(s_rect, Qt.AlignmentFlag.AlignCenter, "★ 最佳")

        # Bottom-right original star rating pill
        if rec.rating > 0:
            stars = rec.star_text
            painter.setFont(f_small)
            sw = painter.fontMetrics().horizontalAdvance(stars) + 10
            r_rect = QRect(thumb_box.right() - sw - 4, thumb_box.bottom() - 24, sw, 20)
            painter.setBrush(QColor(20, 20, 24, 210))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(r_rect, 4, 4)
            painter.setPen(QColor("#F5C451"))
            painter.drawText(r_rect, Qt.AlignmentFlag.AlignCenter, stars)

        # Position number (#1, #2, ...) + Filename line
        name_rect = QRect(card.left() + 8, thumb_box.bottom() + 6, card.width() - 16, 20)
        num_str = f"#{index.row() + 1} "
        painter.setFont(f_bold)
        num_w = painter.fontMetrics().horizontalAdvance(num_str)
        num_rect = QRect(name_rect.left(), name_rect.top(), num_w, name_rect.height())
        painter.setPen(QColor("#7EB6F0"))
        painter.drawText(num_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, num_str)

        fn_rect = QRect(name_rect.left() + num_w + 2, name_rect.top(), max(20, name_rect.width() - num_w - 2), name_rect.height())
        painter.setFont(f_name)
        painter.setPen(QColor("#ECECF0"))
        elided = painter.fontMetrics().elidedText(
            rec.filename, Qt.TextElideMode.ElideMiddle, fn_rect.width()
        )
        painter.drawText(fn_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)

        # Defect tags row
        tags = rec.defect_labels
        tag_y = name_rect.bottom() + 5
        tag_x = card.left() + 8
        painter.setFont(f_small)
        if not tags:
            t_rect = QRect(tag_x, tag_y, 70, 20)
            painter.setBrush(QColor("#2B3D32"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(t_rect, 4, 4)
            painter.setPen(QColor("#7BD89A"))
            painter.drawText(t_rect, Qt.AlignmentFlag.AlignCenter, "画质正常")
        else:
            for tag in tags[:2]:
                tw = painter.fontMetrics().horizontalAdvance(tag) + 12
                if tag_x + tw > card.right() - 8:
                    break
                t_rect = QRect(tag_x, tag_y, tw, 20)
                if tag in ("连拍冗余", "重复图"):
                    painter.setBrush(QColor("#4A3B1E"))
                    fg = QColor("#F5C451")
                else:
                    painter.setBrush(QColor("#4F2323"))
                    fg = QColor("#FF8A8A")
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(t_rect, 4, 4)
                painter.setPen(fg)
                painter.drawText(t_rect, Qt.AlignmentFlag.AlignCenter, tag)
                tag_x += tw + 5

        painter.restore()
