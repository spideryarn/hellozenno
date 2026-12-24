/**
 * Navigation utilities for client-side routing
 */

/**
 * Page types available for navigation
 */
export type PageType = 
  // Source directory/file navigation
  | 'sourcedir'
  | 'sourcefile'
  | 'sourcefile_text'
  | 'sourcefile_words'
  | 'sourcefile_phrases'
  | 'flashcards'
  // Language related pages
  | 'languages'
  | 'wordforms'
  | 'lemmas'
  | 'phrases'
  | 'sentences'
  | 'sources'
  | 'search'
  | 'wordform'
  | 'lemma'
  | 'phrase'
  | 'sentence';

/**
 * Helper function for generating client-side navigation URLs
 * This is separate from API URLs which are used for data fetching
 * 
 * @param page The page type to navigate to
 * @param params Parameters needed for the URL (language code, slugs, etc.)
 * @param query Optional query parameters
 * @returns The full URL string for client-side navigation
 */
export function getPageUrl(
  page: PageType,
  params: Record<string, string | undefined>,
  query?: Record<string, string>
): string {
  let url: string;
  // A word, for one, can contain any character
  const part = (name: string) => encodeURIComponent(String(params[name]));
  
  // Build the appropriate URL based on the page type
  switch (page) {
    // Language pages
    case 'languages':
      url = '/languages';
      break;
    case 'wordforms':
      url = `/language/${part('target_language_code')}/wordforms`;
      break;
    case 'lemmas':
      url = `/language/${part('target_language_code')}/lemmas`;
      break;
    case 'phrases':
      url = `/language/${part('target_language_code')}/phrases`;
      break;
    case 'sentences':
      url = `/language/${part('target_language_code')}/sentences`;
      break;
    case 'search':
      url = `/language/${part('target_language_code')}/search`;
      break;
    case 'sources':
      url = `/language/${part('target_language_code')}/sources`;
      break;
    
    // One word, phrase or sentence
    case 'wordform':
      url = `/language/${part('target_language_code')}/wordform/${part('wordform')}`;
      break;
    case 'lemma':
      url = `/language/${part('target_language_code')}/lemma/${part('lemma')}`;
      break;
    case 'phrase':
      url = `/language/${part('target_language_code')}/phrase/${part('slug')}`;
      break;
    case 'sentence':
      url = `/language/${part('target_language_code')}/sentence/${part('slug')}`;
      break;

    // Source directory/file pages
    case 'sourcedir':
      url = `/language/${part('target_language_code')}/source/${part('sourcedir_slug')}`;
      break;
    case 'sourcefile':
      url = `/language/${part('target_language_code')}/source/${part('sourcedir_slug')}/${part('sourcefile_slug')}`;
      break;
    case 'sourcefile_text':
      url = `/language/${part('target_language_code')}/source/${part('sourcedir_slug')}/${part('sourcefile_slug')}/text`;
      break;
    case 'sourcefile_words':
      url = `/language/${part('target_language_code')}/source/${part('sourcedir_slug')}/${part('sourcefile_slug')}/words`;
      break;
    case 'sourcefile_phrases':
      url = `/language/${part('target_language_code')}/source/${part('sourcedir_slug')}/${part('sourcefile_slug')}/phrases`;
      break;
    
    // Flashcards
    case 'flashcards':
      url = `/language/${part('target_language_code')}/flashcards`;
      break;
    
    default:
      url = '/';
  }
  
  // Add query string if provided
  if (query && Object.keys(query).length > 0) {
    const queryString = Object.entries(query)
      .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
      .join('&');
    url = `${url}?${queryString}`;
  }
  
  return url;
}

/** The login page, which afterwards goes back to this address, its search part included */
export function getLoginUrl(url: Pick<URL, 'pathname' | 'search'>): string {
  return `/auth?next=${encodeURIComponent(url.pathname + url.search)}`;
}
