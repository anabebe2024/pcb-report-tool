"""Reuse the full LS audit against a fresh, versioned snapshot for the patch release."""
from pathlib import Path
import validate_sequence_identity_review as audit


if __name__=='__main__':
    root=Path(__file__).parent
    audit.SOURCE=root/'数据处理工具/样本评估/20261107_层序与观测优选审核/审核库'
    audit.OUT=root/'数据处理工具/样本评估/20261108_v15.8.1验证'
    audit.STORE=audit.OUT/'审核库'
    audit.main()
