import { Menu } from 'lucide-react';
import { mobileNav } from '@/lib/navigation';
import { useRouter } from '@/lib/router';
import { cn } from '@/lib/utils';

/** Bottom navigation for phones: the four destinations used most, plus "More" for the
 * rest. Each target is at least 44 px, the current page is marked with
 * aria-current and a visible label (never colour alone), and the bar clears the
 * home indicator on notched phones. Hidden from tablet width up, where the sidebar
 * takes over. */
export function MobileNav({ onOpenMenu }: { onOpenMenu: () => void }) {
  const { route, navigate } = useRouter();
  const item = 'flex min-h-[3.25rem] flex-1 flex-col items-center justify-center gap-0.5 px-1 text-[11px] font-semibold transition focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand';

  return (
    <nav aria-label="Primary (mobile)" className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-white pb-[env(safe-area-inset-bottom)] md:hidden">
      <ul className="flex">
        {mobileNav.map(({ id, label, icon: Icon }) => {
          const active = route === id;
          return (
            <li key={id} className="flex flex-1">
              <button
                onClick={() => navigate(id)}
                aria-current={active ? 'page' : undefined}
                className={cn(item, active ? 'text-brand' : 'text-ink-soft')}
              >
                <Icon className="h-5 w-5" strokeWidth={active ? 2.2 : 1.8} aria-hidden="true" />
                <span>{label}</span>
                {active && <span aria-hidden="true" className="h-0.5 w-5 rounded-full bg-brand" />}
              </button>
            </li>
          );
        })}
        <li className="flex flex-1">
          <button onClick={onOpenMenu} className={cn(item, 'text-ink-soft')} aria-haspopup="dialog">
            <Menu className="h-5 w-5" strokeWidth={1.8} aria-hidden="true" />
            <span>More</span>
          </button>
        </li>
      </ul>
    </nav>
  );
}
