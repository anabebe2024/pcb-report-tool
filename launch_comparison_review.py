"""Open only the isolated horizontal-comparison review library."""
from launch_grid_review import application
from validate_comparison_layout import OUT


def main():
    app=application(OUT/'审核库')
    app.title('PCB开发审核 · 简洁模式与横向叠层对照 · 非发布版')
    app._switch_view('all')
    app.mainloop()


if __name__=='__main__':main()
