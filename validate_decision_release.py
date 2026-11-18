"""Run the existing eight-photo import verification in a new isolated store."""
from pathlib import Path
import validate_contour_cleanup as validation


if __name__=='__main__':
    validation.OUT=Path(__file__).parent/'数据处理工具/样本评估/20261109_统一发布判定与候选确认'
    validation.main()
